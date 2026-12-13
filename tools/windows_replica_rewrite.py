"""Full-capacity recovery plan for one separately admitted system replica.

The existing V1 writer remains disabled. Native recovery requires an independent
model qualification and a new, exact physical recovery admission.
"""

from __future__ import annotations

import struct
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from firmware.compatibility import check
from firmware.delta_image import SECTOR_BYTES
from tools.json_data import decode_object, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, TAGS, Journal, JournalDirectory, canonical, sha
from tools.windows_backup import digest_string
from tools.windows_replica_rewrite_native import (
    WindowsReplicaRewriteWorker as WindowsReplicaRewriteWorker,  # noqa: PLC0414
)
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater import Drive, logical_table
from tools.windows_updater_inspection import declared_extent
from tools.windows_updater_transaction import RETURN_MARKER

SCHEMA = "aspex.windows.single-replica-recovery-draft.v1"
_REQUIRED_INPUTS = {
    "original_raw_sha256",
    "full_capacity_input_receipt_sha256",
    "model_binary_sha256",
    "model_source_lock_sha256",
}


@dataclass
class LockedSource:
    journal: Journal
    base: bytes
    old_target: bytes
    bindings: dict[str, str]
    names: frozenset[str]
    job_raw: bytes
    state_raw: bytes

    def check(self, *, deep: bool = False) -> None:
        directory, state = self.journal.directory, self.journal.state
        if (
            frozenset(directory.names()) != self.names
            or directory.read("job.json") != self.job_raw
            or directory.read(f"state-{state.generation:08d}.json") != self.state_raw
        ):
            raise OSError("The original interrupted journal changed")
        if deep:
            current = Journal.load(
                directory,
                self.base,
                self.old_target,
                self.bindings,
                self.journal.job.digest,
                context="windows",
            )
            if current.state != state:
                raise OSError("The original interrupted state changed")


@contextmanager
def hold_source(
    path: Path,
    *,
    base: bytes,
    old_target: bytes,
    bindings: dict[str, str],
    job_sha256: str,
    state_sha256: str,
) -> Iterator[LockedSource]:
    """Retain the existing exclusive directory owner without appending to V1."""
    digest_string(state_sha256)
    with WindowsDirectory(path, create=False) as directory:
        names = frozenset(directory.names())
        if RETURN_MARKER in names or any(name.startswith(".tmp-") for name in names):
            raise ValueError("Returned/cancelled or unfinished journal publication")
        journal = Journal.load(
            directory,
            base,
            old_target,
            bindings,
            job_sha256,
            context="windows",
        )
        state = journal.state
        if (
            state.generation != 1
            or state.cursor != 0
            or not state.pending
            or state.complete
            or state.digest != state_sha256
            or not journal.job.batches
            or journal.job.batches[0].tag != 0x70
            or journal.job.batches[0].start != 0
        ):
            raise ValueError("Only the bound first interrupted tag70 write is in scope")
        source = LockedSource(
            journal,
            base,
            old_target,
            dict(bindings),
            names,
            directory.read("job.json"),
            directory.read("state-00000001.json"),
        )
        source.check(deep=True)
        try:
            yield source
        finally:
            source.check(deep=True)


@dataclass(frozen=True)
class RecoveryPlan:
    raw: bytes
    table: bytes
    target: bytes
    peers: tuple[tuple[int, bytes], ...]
    drives: tuple[Drive, ...]
    selected_tag: int = 0x70
    initial: bytes | None = None

    @property
    def digest(self) -> str:
        return sha(self.raw)

    def drive(self, tag: int) -> Drive:
        return next(drive for drive in self.drives if drive.tag == tag)


def prepare_draft(
    source: LockedSource,
    *,
    target: bytes,
    peers: Mapping[int, bytes],
    revision: int,
    input_bindings: Mapping[str, str],
) -> RecoveryPlan:
    """Bind actual full-capacity bytes. No inferred FF suffix or old permission."""
    source.check(deep=True)
    if type(revision) is not int or revision != 17818:
        raise ValueError("The initial recovery draft is Rev17818 only")
    if set(input_bindings) != _REQUIRED_INPUTS:
        raise ValueError("Full-capacity source and exact model identities are required")
    bindings = {key: digest_string(value) for key, value in input_bindings.items()}
    if any(value == "0" * 64 for value in bindings.values()):
        raise ValueError("Placeholder identities cannot bind recovery inputs")
    if bindings["original_raw_sha256"] != source.bindings.get("backup_raw_sha256"):
        raise ValueError("Full-capacity source differs from the original backup")
    identity = check(source.base, revision=revision)
    if identity["exact_original_image"] is not True:
        raise ValueError("Recovery target must be the complete exact original SB")
    peers_copy = dict(peers)
    if set(peers_copy) != {0x50, 0x60}:
        raise ValueError("Exactly tag50 and tag60 must be protected")
    drives = tuple(drive for drive in logical_table(source.journal.job.table) if drive.tag in TAGS)
    snapshots = {0x70: target, **peers_copy}
    records: dict[str, object] = {}
    for drive in drives:
        data = snapshots[drive.tag]
        if (
            type(data) is not bytes
            or len(data) != drive.capacity
            or not 0 < drive.capacity <= MAX_SPAN
            or declared_extent(data[:SECTOR_BYTES], drive.capacity) != len(source.base)
            or data[: len(source.base)] != source.base
        ):
            raise ValueError(
                "Each replica needs a full-capacity original-SB source with explicit tail"
            )
        old = source.journal.job.before[drive.tag]
        if data[: len(old)] != old:
            raise ValueError("Replica known prefix differs from the original preparation")
        records[f"{drive.tag:02x}"] = {
            "drive": drive.number,
            "capacity_bytes": drive.capacity,
            "full_sha256": sha(data),
            "image_sha256": sha(source.base),
            "image_bytes": len(source.base),
            "tail_sha256": sha(data[len(source.base) :]),
            "old_preimage_bytes": len(source.journal.job.before[drive.tag]),
        }
    raw = canonical(
        {
            "schema": SCHEMA,
            "execution_enabled": False,
            "selected_tag": 0x70,
            "protected_tags": [0x60, 0x50],
            "revision": revision,
            "old_job_sha256": source.journal.job.digest,
            "old_state_sha256": source.journal.state.digest,
            "logical_table_hex": source.journal.job.table.hex(),
            "input_bindings": bindings,
            "replicas": records,
            "required_model_revision": "nand-program-bits-v5",
            "actual_model_qualification_present": False,
            "new_physical_admission_required": True,
            "v1_write_permission_reused": False,
            "return_command_permitted": False,
            "restart_policy": "new attempt; recheck peers; fresh erase; program from zero",
        }
    )
    return RecoveryPlan(raw, source.journal.job.table, target, tuple(peers_copy.items()), drives)


@dataclass(frozen=True)
class Mutation:
    raw: bytes
    cdb: bytes
    payload: bytes


class IntentChain:
    """Exact full rewrite sequence, consumed before a native attempt.

    A future worker must independently use this sequence under its existing
    same-handle/endpoint guard. It is not an admission validator or native sink.
    """

    def __init__(self, plan: RecoveryPlan, attempt: str) -> None:
        if len(bytes.fromhex(attempt)) != 16:
            raise ValueError("A fresh attempt identifier is required")
        if type(plan.selected_tag) is not int or plan.selected_tag not in TAGS:
            raise ValueError("Unknown selected system replica")
        self.plan, self.attempt = plan, attempt
        self.step, self.previous = 0, "0" * 64

    def next(self) -> Mutation:
        if self.step == 0:
            kind, start, count, payload = "erase", 0, 0, b""
            cdb = bytes([0xC1, 0x2F, self.plan.selected_tag]).ljust(16, b"\0")
        else:
            kind, start = "program", (self.step - 1) * 4
            sectors = len(self.plan.target) // SECTOR_BYTES
            if start >= sectors:
                raise ValueError("Full programming sequence is already consumed")
            count = min(4, sectors - start)
            payload = self.plan.target[start * SECTOR_BYTES : (start + count) * SECTOR_BYTES]
            cdb = bytes([0xC1, 0x23, self.plan.drive(self.plan.selected_tag).number])
            cdb += struct.pack(">QI", start, count) + b"\0"
        raw = canonical(
            {
                "schema": "aspex.windows.replica-mutation-intent-draft.v1",
                "plan_sha256": self.plan.digest,
                "attempt": self.attempt,
                "step": self.step,
                "previous_sha256": self.previous,
                "kind": kind,
                "start_sector": start,
                "sector_count": count,
                "cdb_hex": cdb.hex(),
                "payload_sha256": sha(payload),
            }
        )
        return Mutation(raw, cdb, payload)

    def consume(self, mutation: Mutation) -> None:
        if mutation != self.next():
            raise ValueError("Wrong, reordered or repeated mutation intent")
        self.previous = sha(mutation.raw)
        self.step += 1  # Consume before dispatch. A lost response cannot retry.


class DraftTransport(Protocol):
    """Offline exercise boundary only; no Windows implementation exists."""

    def read(self, cdb: bytes, length: int) -> bytes: ...
    def mutate(self, mutation: Mutation) -> None: ...


def _read(transport: DraftTransport, source: LockedSource, cdb: bytes, length: int) -> bytes:
    source.check()
    data = transport.read(cdb, length)
    if len(data) != length:
        raise OSError("Incomplete read; stop this attempt")
    return data


def _metadata(transport: DraftTransport, source: LockedSource, plan: RecoveryPlan) -> None:
    count = int.from_bytes(
        _read(transport, source, bytes.fromhex("c00500").ljust(16, b"\0"), 2), "big"
    )
    if not 1 <= count <= 8:
        raise ValueError("Invalid live logical-drive count")
    table = _read(transport, source, bytes([0xC0, 5, count]).ljust(16, b"\0"), 2 + 11 * count)
    if table != plan.table:
        raise ValueError("Full-capacity geometry changed")
    for drive in plan.drives:
        if (
            int.from_bytes(
                _read(transport, source, bytes([0xC0, 0x12, drive.number]).ljust(16, b"\0"), 4),
                "big",
            )
            != SECTOR_BYTES
        ):
            raise ValueError("System sector size changed")


def _verify(transport: DraftTransport, source: LockedSource, drive: Drive, data: bytes) -> None:
    for start in range(0, drive.capacity // SECTOR_BYTES, 4):
        count = min(4, drive.capacity // SECTOR_BYTES - start)
        cdb = bytes([0xC0, 0x13, drive.number]) + struct.pack(">QI", start, count) + b"\0"
        if (
            _read(transport, source, cdb, count * SECTOR_BYTES)
            != data[start * SECTOR_BYTES : (start + count) * SECTOR_BYTES]
        ):
            raise OSError(f"Full replica differs: tag{drive.tag:02x}, sector{start}")


def _execute_sequence(
    source: LockedSource,
    plan: RecoveryPlan,
    directory: JournalDirectory,
    transport: DraftTransport,
    *,
    attempt: str,
) -> dict[str, object]:
    """Run the exact sequence on an already-owned transport; no device discovery."""
    source.check(deep=True)
    document = decode_object(plan.raw)
    expected = prepare_draft(
        source,
        target=plan.target,
        peers=dict(plan.peers),
        revision=17818,
        input_bindings={
            str_value(key): str_value(value)
            for key, value in object_value(document.get("input_bindings")).items()
        },
    )
    if expected != plan:
        raise ValueError("Recovery plan differs from the locked source and full inputs")
    if set(directory.names()) - {".lock"}:
        raise ValueError("Every attempt requires a new, empty independent directory")
    directory.publish("plan.json", plan.raw)
    directory.publish("target-full.bin", plan.target)
    for tag, data in plan.peers:
        directory.publish(f"peer-{tag:02x}-full.bin", data)
    chain = IntentChain(plan, attempt)
    directory.publish("attempt.json", canonical({"attempt": attempt, "plan_sha256": plan.digest}))
    phase = "preflight"
    try:
        _metadata(transport, source, plan)
        for tag, data in plan.peers:
            _verify(transport, source, plan.drive(tag), data)
        _metadata(transport, source, plan)
        directory.publish("peers-verified.json", canonical({"plan_sha256": plan.digest}))
        for step in range(1 + (len(plan.target) // SECTOR_BYTES + 3) // 4):
            phase = "erase" if step == 0 else "program"
            mutation = chain.next()
            name = f"intent-{step:08d}.json"
            directory.publish(name, mutation.raw)
            if directory.read(name) != mutation.raw:
                raise OSError("Durable intent changed")
            source.check()
            chain.consume(mutation)
            transport.mutate(mutation)
            if step == 0:
                phase = "erased-readback"
                _verify(transport, source, plan.drive(0x70), b"\xff" * len(plan.target))
                directory.publish("erased-verified.json", canonical({"bytes": len(plan.target)}))
        phase = "complete-readback"
        _verify(transport, source, plan.drive(0x70), plan.target)
        for tag, data in plan.peers:
            _verify(transport, source, plan.drive(tag), data)
        _metadata(transport, source, plan)
        source.check(deep=True)
        result = {
            "schema": SCHEMA,
            "sequence_complete": True,
            "plan_sha256": plan.digest,
            "attempt": attempt,
            "c031_issued": False,
        }
        directory.publish("sequence-complete.json", canonical(result))
        return result
    except BaseException as error:
        try:
            directory.publish(
                "failure.json",
                canonical(
                    {
                        "phase": phase,
                        "error": str(error),
                        "restart_requires_fresh_erase": True,
                        "consumed_intents": chain.step,
                    }
                ),
            )
        except (OSError, ValueError) as publication_error:
            error.add_note(f"Failure publication also failed: {publication_error}")
        raise


def _exercise_attempt(
    source: LockedSource,
    plan: RecoveryPlan,
    directory: JournalDirectory,
    transport: DraftTransport,
) -> dict[str, object]:
    """Offline fixture entry; never constructs a Windows worker."""
    result = _execute_sequence(source, plan, directory, transport, attempt=uuid.uuid4().hex)
    result.update(offline_exercise_complete=True, physical_execution=False)
    directory.publish("exercise-complete.json", canonical(result))
    return result
