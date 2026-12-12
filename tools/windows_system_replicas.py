"""Durable V2 system-replica transactions; no physical admission is implied.

The native V1 delta writer remains forbidden. This module owns full images and
per-replica checkpoints. An attempt is never resumed inside programmed NAND.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from firmware.compatibility import check
from firmware.delta_image import SECTOR_BYTES
from firmware.replica_image import GrowthReplacement
from firmware.replica_image import plan as image_plan
from tools.json_data import decode_object, object_value, str_value
from tools.model_deploy_journal import TAGS, JournalDirectory, canonical, geometry, sha
from tools.windows_backup import digest_string
from tools.windows_replica_rewrite import IntentChain, Mutation, RecoveryPlan
from tools.windows_replica_rewrite_native import NativeSequence
from tools.windows_updater import logical_table
from tools.windows_updater_worker import UnconfirmedWorkerExitError

if TYPE_CHECKING:
    from tools.usb_journal import EventJournal
    from tools.windows_replica_rewrite_native import WindowsReplicaRewriteWorker
    from tools.windows_system_replicas_admission import Admission


SCHEMA = "aspex.windows.system-replicas-plan.v2"
ORDER = (0x70, 0x60, 0x50)
_BINDINGS = {
    "backup_raw_sha256",
    "full_capture_sha256",
    "target_proof_sha256",
    "original_replica_receipt_sha256",
}
_ZERO = "0" * 64


def _digest(value: str) -> str:
    value = digest_string(value)
    if value == _ZERO:
        raise ValueError("Placeholder input identities cannot authorize a transaction")
    return value


@dataclass(frozen=True)
class SystemPlan:
    raw: bytes
    table: bytes
    base: bytes
    target: bytes
    original_sb: bytes
    before: tuple[tuple[int, bytes], ...]
    after: tuple[tuple[int, bytes], ...]
    originals: tuple[tuple[int, bytes], ...]

    @property
    def digest(self) -> str:
        return sha(self.raw)

    def validate(self) -> None:
        doc = decode_object(self.raw)
        growth: dict[int, GrowthReplacement] = {}
        for key, item in object_value(doc.get("growth_replacements")).items():
            fields = object_value(item)
            start, end = fields.get("start"), fields.get("end")
            if type(start) is not int or type(end) is not int:
                raise ValueError("Exact growth boundaries required")
            growth[int(key, 16)] = GrowthReplacement(
                start,
                end,
                str_value(fields["before_sha256"]),
                str_value(fields["target_sha256"]),
            )
        expected = prepare(
            self.base,
            self.target,
            self.table,
            dict(self.before),
            original_sb=self.original_sb,
            originals=dict(self.originals),
            operation=str_value(doc.get("operation")),
            input_bindings={
                key: str_value(value)
                for key, value in object_value(doc.get("input_bindings")).items()
            },
            growth_replacements=growth,
        )
        if expected != self:
            raise ValueError("Full-replica plan differs from its complete frozen inputs")

    def phase(self, cursor: int, state_sha256: str, *, pending: bool) -> RecoveryPlan:
        if type(cursor) is not int or not 0 <= cursor < 3:
            raise ValueError("No remaining replica")
        _digest(state_sha256)
        tag = ORDER[cursor]
        before, after = dict(self.before), dict(self.after)
        peers = tuple(
            (peer, after[peer] if ORDER.index(peer) < cursor else before[peer])
            for peer in ORDER
            if peer != tag
        )
        raw = canonical(
            {
                "schema": "aspex.windows.system-replica-phase.v2",
                "transaction_sha256": self.digest,
                "state_sha256": state_sha256,
                "cursor": cursor,
                "selected_tag": tag,
                "target_sha256": sha(after[tag]),
                "initial_sha256": None if pending else sha(before[tag]),
                "peer_sha256": {f"{peer:02x}": sha(data) for peer, data in peers},
                "return_command_permitted": False,
            }
        )
        drives = tuple(d for d in logical_table(self.table) if d.tag in TAGS)
        return RecoveryPlan(
            raw,
            self.table,
            after[tag],
            peers,
            drives,
            selected_tag=tag,
            initial=None if pending else before[tag],
        )


def prepare(
    base: bytes,
    target: bytes,
    table: bytes,
    before: Mapping[int, bytes],
    *,
    original_sb: bytes,
    originals: Mapping[int, bytes],
    operation: str,
    input_bindings: Mapping[str, str],
    growth_replacements: Mapping[int, GrowthReplacement] | None = None,
) -> SystemPlan:
    """Prepare install/update/stock restoration from complete observed replicas."""
    if operation not in {"install", "update", "restore-original"}:
        raise ValueError("An explicit V2 lifecycle operation is required")
    replacements = dict(growth_replacements or {})
    keys = _BINDINGS | ({"growth_review_sha256"} if replacements else set())
    if set(input_bindings) != keys:
        raise ValueError("Complete capture, original archive and target proof bindings required")
    bindings = {key: _digest(value) for key, value in input_bindings.items()}
    if set(before) != set(ORDER) or set(originals) != set(ORDER):
        raise ValueError("All three complete current and original replicas are required")
    original_identity = check(original_sb)
    if original_identity["exact_original_image"] is not True:
        raise ValueError("Original replica archive must contain the exact factory SB")
    # Validate archived originals independently of the current installation.
    archive = image_plan(
        original_sb,
        original_sb,
        table,
        originals,
        sector_bytes=dict.fromkeys(ORDER, SECTOR_BYTES),
        expected_preimage_sha256={tag: sha(originals[tag]) for tag in ORDER},
    )
    archive_identity = (archive.base["revision"], archive.base["profile_sha256"])
    base_identity, target_identity = check(base), check(target)
    if any(
        (value["revision"], value["profile_sha256"]) != archive_identity
        for value in (base_identity, target_identity)
    ):
        raise ValueError("Current, target and preserved original profiles differ")
    geometry(table, max(len(data) for data in originals.values()))
    if operation == "install" and target_identity["exact_original_image"]:
        raise ValueError("Installation requires an Aspex target, not the exact original image")
    if operation == "install" and (base != original_sb or dict(before) != dict(originals)):
        raise ValueError("Initial installation must retain every original capacity byte")
    if operation == "update" and (
        base_identity["exact_original_image"] or target_identity["exact_original_image"]
    ):
        raise ValueError("Update cannot silently substitute installation or restoration")
    if operation == "restore-original":
        if target != original_sb or replacements:
            raise ValueError("Restoration uses exact original full images, without growth")
        # Verify the actual current full inputs, but never compose a shortened
        # original SB over an Aspex suffix. Restore the archived capacity bytes.
        image_plan(
            base,
            base,
            table,
            before,
            sector_bytes=dict.fromkeys(ORDER, SECTOR_BYTES),
            expected_preimage_sha256={tag: sha(before[tag]) for tag in ORDER},
        )
        after = dict(originals)
        construction: object = {"exact_original_capacities_restored": True}
    else:
        built = image_plan(
            base,
            target,
            table,
            before,
            sector_bytes=dict.fromkeys(ORDER, SECTOR_BYTES),
            expected_preimage_sha256={tag: sha(before[tag]) for tag in ORDER},
            growth_replacements=replacements,
        )
        after = {item.tag: item.image for item in built.replicas}
        construction = built.record()
    raw = canonical(
        {
            "schema": SCHEMA,
            "operation": operation,
            "order": list(ORDER),
            "logical_table_sha256": sha(table),
            "base_sha256": sha(base),
            "target_sha256": sha(target),
            "original_sb_sha256": sha(original_sb),
            "input_bindings": bindings,
            "replicas": {
                f"{tag:02x}": {
                    "capacity_bytes": len(before[tag]),
                    "before_sha256": sha(before[tag]),
                    "after_sha256": sha(after[tag]),
                    "original_sha256": sha(originals[tag]),
                }
                for tag in ORDER
            },
            "growth_replacements": {
                f"{tag:02x}": {
                    "start": item.start,
                    "end": item.end,
                    "before_sha256": item.before_sha256,
                    "target_sha256": item.target_sha256,
                }
                for tag, item in replacements.items()
            },
            "construction": construction,
            "restart_policy": "new attempt, verify peers, erase selected replica, program from zero",
            "v1_permission_reused": False,
            "physical_execution_authorized": False,
            "c031_permitted": False,
        }
    )
    return SystemPlan(
        raw,
        table,
        base,
        target,
        original_sb,
        tuple((tag, before[tag]) for tag in ORDER),
        tuple((tag, after[tag]) for tag in ORDER),
        tuple((tag, originals[tag]) for tag in ORDER),
    )


@dataclass(frozen=True)
class State:
    raw: bytes
    generation: int
    cursor: int
    pending: bool
    attempt: str | None

    @property
    def digest(self) -> str:
        return sha(self.raw)


class Transaction:
    """Append-only records using the existing exclusive durable directory."""

    def __init__(self, directory: JournalDirectory, plan: SystemPlan, state: State) -> None:
        self.directory, self.plan, self.state = directory, plan, state

    @classmethod
    def create(cls, directory: JournalDirectory, plan: SystemPlan) -> Transaction:
        plan.validate()
        if set(directory.names()) - {".lock"}:
            raise ValueError("V2 requires an empty new transaction, never a V1 journal")
        for name, data in cls._payloads(plan).items():
            directory.publish(name, data)
        directory.publish("transaction.json", plan.raw)
        raw = canonical(
            {
                "schema": "aspex.windows.system-replicas-state.v2",
                "plan_sha256": plan.digest,
                "generation": 0,
                "previous_sha256": _ZERO,
                "cursor": 0,
                "pending": False,
                "attempt": None,
                "kind": "prepared",
            }
        )
        directory.publish("state-00000000.json", raw)
        return cls(directory, plan, State(raw, 0, 0, False, None))

    @staticmethod
    def _payloads(plan: SystemPlan) -> dict[str, bytes]:
        result = {
            "base.sb": plan.base,
            "target.sb": plan.target,
            "original.sb": plan.original_sb,
            "logical-table.bin": plan.table,
        }
        for label, items in [
            ("before", plan.before),
            ("after", plan.after),
            ("original", plan.originals),
        ]:
            result.update({f"{label}-{tag:02x}.bin": data for tag, data in items})
        return result

    @classmethod
    def open(cls, directory: JournalDirectory, expected_sha256: str) -> Transaction:
        raw = directory.read("transaction.json")
        if sha(raw) != _digest(expected_sha256):
            raise ValueError("Independently selected V2 transaction identity differs")
        plan = SystemPlan(
            raw,
            directory.read("logical-table.bin"),
            directory.read("base.sb"),
            directory.read("target.sb"),
            directory.read("original.sb"),
            tuple((tag, directory.read(f"before-{tag:02x}.bin")) for tag in ORDER),
            tuple((tag, directory.read(f"after-{tag:02x}.bin")) for tag in ORDER),
            tuple((tag, directory.read(f"original-{tag:02x}.bin")) for tag in ORDER),
        )
        return cls.load(directory, plan)

    @classmethod
    def load(cls, directory: JournalDirectory, plan: SystemPlan) -> Transaction:
        plan.validate()
        if directory.read("transaction.json") != plan.raw:
            raise ValueError("Different or legacy transaction")
        for name, data in cls._payloads(plan).items():
            if directory.read(name) != data:
                raise ValueError("A complete preserved transaction image changed")
        names = set(directory.names()) - {".lock"}
        states = sorted(name for name in names if re.fullmatch(r"state-[0-9]{8}\.json", name))
        expected_names = set(cls._payloads(plan)) | {"transaction.json"} | set(states)
        if names != expected_names or not states:
            raise ValueError("Unknown files or incomplete durable publication")
        previous: State | None = None
        used_attempts: set[str] = set()
        for generation, name in enumerate(states):
            if name != f"state-{generation:08d}.json":
                raise ValueError("Missing transaction generation")
            raw = directory.read(name)
            fields = decode_object(raw)
            cls._validate_state(fields, generation, plan, previous)
            cursor = fields["cursor"]
            assert type(cursor) is int
            pending = fields["pending"]
            assert type(pending) is bool
            attempt = fields["attempt"]
            assert attempt is None or isinstance(attempt, str)
            if fields.get("kind") == "begin":
                assert isinstance(attempt, str)
                if attempt in used_attempts:
                    raise ValueError("Reused replica attempt identifier")
                used_attempts.add(attempt)
            previous = State(raw, generation, cursor, pending, attempt)
        assert previous is not None
        return cls(directory, plan, previous)

    @staticmethod
    def _validate_state(
        fields: dict[str, object],
        generation: int,
        plan: SystemPlan,
        previous: State | None,
    ) -> None:
        if (
            fields.get("schema") != "aspex.windows.system-replicas-state.v2"
            or fields.get("plan_sha256") != plan.digest
            or type(fields.get("generation")) is not int
            or fields["generation"] != generation
            or fields.get("previous_sha256") != (previous.digest if previous else _ZERO)
        ):
            raise ValueError("Broken V2 transaction state chain")
        cursor, pending, attempt = (
            fields.get("cursor"),
            fields.get("pending"),
            fields.get("attempt"),
        )
        if type(cursor) is not int or not 0 <= cursor <= 3 or type(pending) is not bool:
            raise ValueError("Invalid V2 cursor")
        if previous is None:
            if fields.get("kind") != "prepared" or cursor != 0 or pending or attempt is not None:
                raise ValueError("Invalid initial state")
            return
        if fields.get("kind") == "begin":
            if (
                cursor != previous.cursor
                or cursor == 3
                or pending is not True
                or not isinstance(attempt, str)
                or re.fullmatch(r"[0-9a-f]{32}", attempt) is None
                or attempt == previous.attempt
            ):
                raise ValueError("Invalid or repeated replica attempt")
            if previous.pending:
                _digest(str_value(fields.get("restart_admission_sha256")))
                _digest(str_value(fields.get("previous_worker_exit_sha256")))
        elif fields.get("kind") == "verified":
            if (
                not previous.pending
                or cursor != previous.cursor + 1
                or pending
                or attempt != previous.attempt
                or fields.get("worker_closed") is not True
            ):
                raise ValueError("Cannot advance before complete verification and worker close")
            result = object_value(fields.get("attempt_result"))
            if sha(canonical(result)) != fields.get("attempt_result_sha256"):
                raise ValueError("Replica completion result changed")
            Transaction._validate_completion(result, plan, previous)
        else:
            raise ValueError("Unknown V2 state transition")

    def check(self, *, deep: bool = False) -> None:
        if (
            self.directory.read("transaction.json") != self.plan.raw
            or self.directory.read(f"state-{self.state.generation:08d}.json") != self.state.raw
        ):
            raise OSError("Retained V2 transaction changed")
        if deep and self.load(self.directory, self.plan).state != self.state:
            raise OSError("Another transaction generation appeared")

    def _append(self, fields: dict[str, object]) -> State:
        self.check(deep=True)
        fields.update(
            schema="aspex.windows.system-replicas-state.v2",
            plan_sha256=self.plan.digest,
            generation=self.state.generation + 1,
            previous_sha256=self.state.digest,
        )
        self._validate_state(fields, self.state.generation + 1, self.plan, self.state)
        raw = canonical(fields)
        name = f"state-{self.state.generation + 1:08d}.json"
        self.directory.publish(name, raw)
        cursor, pending, attempt = fields["cursor"], fields["pending"], fields["attempt"]
        assert type(cursor) is int and type(pending) is bool and isinstance(attempt, str)
        self.state = State(raw, self.state.generation + 1, cursor, pending, attempt)
        return self.state

    def preview_begin(
        self,
        attempt: str,
        *,
        restart_admission_sha256: str | None = None,
        previous_worker_exit_sha256: str | None = None,
    ) -> dict[str, object]:
        self.check(deep=True)
        if self.state.pending != (restart_admission_sha256 is not None):
            raise ValueError("Interrupted replica needs a separate restart admission")
        if self.state.pending != (previous_worker_exit_sha256 is not None):
            raise ValueError("Previous native worker exit must be independently confirmed")
        for generation in range(self.state.generation + 1):
            previous = decode_object(self.directory.read(f"state-{generation:08d}.json"))
            if previous.get("attempt") == attempt:
                raise ValueError("Every replica attempt requires a fresh identifier")
        fields: dict[str, object] = {
            "schema": "aspex.windows.system-replicas-state.v2",
            "plan_sha256": self.plan.digest,
            "generation": self.state.generation + 1,
            "previous_sha256": self.state.digest,
            "kind": "begin",
            "cursor": self.state.cursor,
            "pending": True,
            "attempt": attempt,
            "restart_admission_sha256": restart_admission_sha256,
            "previous_worker_exit_sha256": previous_worker_exit_sha256,
        }
        self._validate_state(fields, self.state.generation + 1, self.plan, self.state)
        return fields

    def begin(
        self,
        attempt: str,
        *,
        restart_admission_sha256: str | None = None,
        previous_worker_exit_sha256: str | None = None,
    ) -> State:
        return self._append(
            self.preview_begin(
                attempt,
                restart_admission_sha256=restart_admission_sha256,
                previous_worker_exit_sha256=previous_worker_exit_sha256,
            )
        )

    @staticmethod
    def _validate_completion(value: dict[str, object], plan: SystemPlan, state: State) -> None:
        if state.cursor >= 3 or not state.pending:
            raise ValueError("No pending replica completion")
        tag = ORDER[state.cursor]
        phase = plan.phase(state.cursor, state.digest, pending=True)
        if (
            value.get("schema") != "aspex.windows.system-replica-complete.v2"
            or value.get("transaction_sha256") != plan.digest
            or value.get("state_sha256") != state.digest
            or value.get("attempt") != state.attempt
            or type(value.get("selected_tag")) is not int
            or value.get("selected_tag") != tag
            or value.get("sequence_complete") is not True
            or value.get("worker_closed") is not True
            or value.get("c031_issued") is not False
            or value.get("target_sha256") != sha(phase.target)
            or value.get("peer_sha256") != {f"{peer:02x}": sha(data) for peer, data in phase.peers}
        ):
            raise ValueError("Exact full target/peer result and confirmed worker exit required")

    def verified(self, result: bytes) -> State:
        value = decode_object(result)
        if canonical(value) != result:
            raise ValueError("Canonical completion record required")
        self._validate_completion(value, self.plan, self.state)
        return self._append(
            {
                "kind": "verified",
                "cursor": self.state.cursor + 1,
                "pending": False,
                "attempt": self.state.attempt,
                "worker_closed": True,
                "attempt_result_sha256": sha(result),
                "attempt_result": value,
            }
        )


class OwnedTransport(Protocol):
    """An already admitted same-handle owner; no discovery or raw write entry."""

    def read(self, cdb: bytes, length: int) -> bytes: ...
    def mutate(self, mutation: Mutation) -> None: ...
    def finish(self) -> None: ...
    def close(self) -> None: ...


def execute_replica(
    transaction: Transaction,
    directory: JournalDirectory,
    transport: OwnedTransport,
    *,
    attempt: str,
    restart_admission_sha256: str | None = None,
    previous_worker_exit_sha256: str | None = None,
) -> dict[str, object]:
    """Execute one phase; retain pending state on any ambiguous or failed call.

    Physical callers must validate a V2 admission before constructing transport.
    The Manager and its native child independently validate that admission.
    """
    transaction.check(deep=True)
    if set(directory.names()) - {".lock"}:
        raise ValueError("Each replica attempt needs a fresh independent directory")
    if transaction.state.cursor == 3:
        raise ValueError("Transaction already complete")
    state_before = transaction.state
    # Bind the phase to the pending state that will be durably published below.
    fields = transaction.preview_begin(
        attempt,
        restart_admission_sha256=restart_admission_sha256,
        previous_worker_exit_sha256=previous_worker_exit_sha256,
    )
    phase = transaction.plan.phase(
        state_before.cursor, sha(canonical(fields)), pending=state_before.pending
    )
    directory.publish("plan.json", phase.raw)
    directory.publish("attempt.json", canonical({"attempt": attempt, "plan_sha256": phase.digest}))
    guard, chain = NativeSequence(phase, attempt), IntentChain(phase, attempt)

    state: State | None = None
    close_attempted = False
    try:
        while guard.current is not None:
            transaction.check()
            step = guard.current
            if step.expected is not None:
                guard.read(step.cdb, len(step.expected), transport.read)
                continue
            if state is None:
                state = transaction.begin(
                    attempt,
                    restart_admission_sha256=restart_admission_sha256,
                    previous_worker_exit_sha256=previous_worker_exit_sha256,
                )
                if state.digest != sha(canonical(fields)):
                    raise OSError("Published phase state differs")
            mutation = chain.next()
            name = f"intent-{chain.step:08d}.json"
            directory.publish(name, mutation.raw)
            if directory.read(name) != mutation.raw:
                raise OSError("Durable mutation intent changed")
            transaction.check()
            chain.consume(mutation)
            guard.take_mutation(mutation.raw)
            transport.mutate(mutation)
            guard.mutation_completed()
        assert state is not None
        guard.finish()
        transport.finish()
        close_attempted = True
        transport.close()
        result = {
            "schema": "aspex.windows.system-replica-complete.v2",
            "transaction_sha256": transaction.plan.digest,
            "state_sha256": state.digest,
            "attempt": attempt,
            "selected_tag": phase.selected_tag,
            "sequence_complete": True,
            "worker_closed": True,
            "c031_issued": False,
            "target_sha256": sha(phase.target),
            "peer_sha256": {f"{tag:02x}": sha(data) for tag, data in phase.peers},
        }
        raw = canonical(result)
        directory.publish("complete.json", raw)
        transaction.verified(raw)
        return result
    except UnconfirmedWorkerExitError:
        # The Manager retains its ExitStack. Never close/reopen or retry here.
        raise
    except BaseException:
        if not close_attempted:
            transport.close()
        raise


def open_native_v2(
    plan: RecoveryPlan,
    *,
    admission: Admission,
    directory: JournalDirectory,
    source_check: Callable[[], None],
    pending_check: Callable[[], None],
    trace: EventJournal,
) -> WindowsReplicaRewriteWorker:
    from tools.windows_replica_rewrite_native import WindowsReplicaRewriteWorker
    from tools.windows_system_replicas_admission import Admission

    if not isinstance(admission, Admission):
        raise TypeError("Independent V2 admission is required")
    admission.validate_bound(
        plan, admission.endpoint, admission.storage_identity_sha256, admission.attempt
    )
    return WindowsReplicaRewriteWorker(
        plan,
        admission=admission,
        directory=directory,
        source_check=source_check,
        pending_check=pending_check,
        trace=trace,
    )
