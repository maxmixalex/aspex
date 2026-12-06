"""Pure AXURJNL2 codec and structural transitions; never an apply permission.

No original-OS, disk, deletion, updater or old-receipt promotion is implemented.
Evidence parameters come from a future trusted verifier, not from a host claim.
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from dataclasses import dataclass
from enum import IntEnum

RECORD_BYTES = 512
MAX_ACTIONS = 65536
MAX_PURGES = 64
ZERO = bytes(32)


class Phase(IntEnum):
    PREPARING = 1
    CAPTURED = 2
    BACKUP_VERIFIED = 3
    AUTHORIZED = 4
    APPLYING = 5
    DATA_VERIFIED = 6
    FINAL_PURGE_READY = 7
    FINAL_PURGING = 8
    TERMINAL_SEALED = 9
    CANCELLED = 10


class Binding(IntEnum):
    PLAN = 0
    NATIVE_CAPTURE = 1
    SEMANTIC_HEADER = 2
    BACKUP_RECEIPT = 3
    ACTIVE_IDENTITY = 4
    FINALIZER_IMAGE = 5
    ORIGINAL_IMAGE = 6
    EXPECTED_CAPSULE = 7
    STARTUP_WITNESS = 8
    INITIAL_AUTHORIZATION = 9
    TERMINAL_INVENTORY = 10
    PREVIOUS_RECORD = 11
    PENDING_ACTION = 12


class EvidenceKind(IntEnum):
    NONE = 0
    ACTION = 1
    CAPSULE = 2


@dataclass(frozen=True)
class Evidence:
    kind: EvidenceKind
    digest: bytes = ZERO


@dataclass(frozen=True)
class Record:
    generation: int
    phase: Phase
    transaction: bytes
    capture_sequence: int
    boot_sequence: int
    cursor: int
    total: int
    hashes: tuple[bytes, ...]
    status: int = 0
    typed: int = 0
    operation: int = 1
    flags: int = 0


def _required(phase: Phase) -> set[Binding]:
    required = {
        Binding.ACTIVE_IDENTITY,
        Binding.FINALIZER_IMAGE,
        Binding.ORIGINAL_IMAGE,
        Binding.STARTUP_WITNESS,
    }
    if phase >= Phase.CAPTURED:
        required.update((Binding.PLAN, Binding.NATIVE_CAPTURE, Binding.SEMANTIC_HEADER))
    if phase >= Phase.BACKUP_VERIFIED:
        required.add(Binding.BACKUP_RECEIPT)
    if phase >= Phase.AUTHORIZED:
        required.add(Binding.INITIAL_AUTHORIZATION)
    if phase >= Phase.DATA_VERIFIED:
        required.add(Binding.TERMINAL_INVENTORY)
    if phase >= Phase.FINAL_PURGE_READY:
        required.add(Binding.EXPECTED_CAPSULE)
    return required


def validate(record: Record) -> None:
    r = record
    if not isinstance(r.phase, Phase):
        raise TypeError("A supported Phase is required")
    for value in (
        r.generation,
        r.capture_sequence,
        r.boot_sequence,
        r.cursor,
        r.total,
        r.typed,
        r.operation,
        r.flags,
    ):
        if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
            raise ValueError("Record integer is outside uint32")
    if type(r.status) is not int or not -(2**31) <= r.status < 2**31:
        raise ValueError("Diagnostic status is outside int32")
    if (
        not r.generation
        or r.operation != 1
        or r.flags
        or not r.boot_sequence
        or type(r.transaction) is not bytes
        or len(r.transaction) != 16
        or not any(r.transaction)
        or len(r.hashes) != 13
        or any(type(value) is not bytes or len(value) != 32 for value in r.hashes)
    ):
        raise ValueError("Invalid v2 removal identity or field dimensions")
    if (r.generation == 1 and r.phase != Phase.PREPARING) or (
        bool(any(r.hashes[Binding.PREVIOUS_RECORD])) != (r.generation != 1)
    ):
        raise ValueError("Initial/linked generation differs")
    level = r.phase
    if level == Phase.CANCELLED:
        level = (
            Phase.BACKUP_VERIFIED
            if any(r.hashes[Binding.BACKUP_RECEIPT])
            else Phase.CAPTURED
            if any(r.hashes[Binding.PLAN])
            else Phase.PREPARING
        )
    required = _required(level)
    for binding in Binding:
        if binding in (Binding.PREVIOUS_RECORD, Binding.PENDING_ACTION):
            continue
        if bool(any(r.hashes[binding])) != (binding in required):
            raise ValueError("Binding is absent or appears before its defined phase")
    if level == Phase.PREPARING:
        if r.capture_sequence or r.cursor or r.total or r.typed:
            raise ValueError("PREPARING cannot commit an unavailable plan")
    elif (
        not r.capture_sequence
        or not 1 <= r.total <= MAX_ACTIONS
        or not 0 <= r.typed < r.total
        or r.total - r.typed > MAX_PURGES
        or r.cursor > r.total
    ):
        raise ValueError("Plan or cursor bound differs")
    pending = bool(any(r.hashes[Binding.PENDING_ACTION]))
    if r.phase == Phase.APPLYING:
        if (
            not r.typed
            or r.cursor > r.typed
            or (pending and r.cursor == r.typed)
            or (not pending and not r.cursor)
        ):
            raise ValueError("Typed-action cursor/pending state differs")
    elif r.phase == Phase.FINAL_PURGING:
        if (
            r.cursor < r.typed
            or (pending and r.cursor == r.total)
            or (not pending and r.cursor == r.typed)
        ):
            raise ValueError("Terminal-action cursor/pending state differs")
    elif pending:
        raise ValueError("This phase cannot contain a pending action")
    elif r.phase in (Phase.DATA_VERIFIED, Phase.FINAL_PURGE_READY):
        if r.cursor != r.typed:
            raise ValueError("Typed prefix is not complete")
    elif r.phase == Phase.TERMINAL_SEALED:
        if r.cursor != r.total:
            raise ValueError("Terminal suffix is not complete")
    elif r.cursor:
        raise ValueError("Pre-apply/cancelled cursor must be zero")


def encode(record: Record) -> bytes:
    validate(record)
    r = record
    result = bytearray(RECORD_BYTES)
    struct.pack_into(
        "<8s6I16s4I",
        result,
        0,
        b"AXURJNL2",
        2,
        RECORD_BYTES,
        r.generation,
        r.phase,
        r.operation,
        r.flags,
        r.transaction,
        r.capture_sequence,
        r.boot_sequence,
        r.cursor,
        r.total,
    )
    result[64:480] = b"".join(r.hashes)
    struct.pack_into("<iI", result, 480, r.status, r.typed)
    struct.pack_into("<I", result, 508, zlib.crc32(result[:508]))
    return bytes(result)


def decode(data: bytes) -> Record:
    if len(data) != RECORD_BYTES:
        raise ValueError("The journal must contain exactly 512 bytes")
    header = struct.unpack_from("<8s6I16s4I", data)
    if header[:3] != (b"AXURJNL2", 2, RECORD_BYTES) or any(data[488:508]):
        raise ValueError("Wrong v2 journal identity or reserved bytes")
    if struct.unpack_from("<I", data, 508)[0] != zlib.crc32(data[:508]):
        raise ValueError("Journal CRC differs")
    record = Record(
        generation=header[3],
        phase=Phase(header[4]),
        operation=header[5],
        flags=header[6],
        transaction=header[7],
        capture_sequence=header[8],
        boot_sequence=header[9],
        cursor=header[10],
        total=header[11],
        hashes=tuple(data[at : at + 32] for at in range(64, 480, 32)),
        status=struct.unpack_from("<i", data, 480)[0],
        typed=struct.unpack_from("<I", data, 484)[0],
    )
    validate(record)
    return record


def chain(previous: Record, following: Record) -> EvidenceKind:
    """Return required external verification, never an apply authorization."""
    a, b = previous, following
    validate(a)
    validate(b)
    if (
        a.generation == 0xFFFFFFFF
        or b.generation != a.generation + 1
        or a.transaction != b.transaction
        or a.boot_sequence != b.boot_sequence
        or b.hashes[Binding.PREVIOUS_RECORD] != hashlib.sha256(encode(a)).digest()
    ):
        raise ValueError("Generation, previous SHA or immutable identity differs")
    for binding in Binding:
        if binding in (Binding.PREVIOUS_RECORD, Binding.PENDING_ACTION):
            continue
        if (
            a.phase == b.phase or b.phase == Phase.CANCELLED or any(a.hashes[binding])
        ) and a.hashes[binding] != b.hashes[binding]:
            raise ValueError("An existing binding changed or a checkpoint introduced one")
    if not (a.phase == Phase.PREPARING and b.phase == Phase.CAPTURED) and (
        (a.capture_sequence, a.total, a.typed) != (b.capture_sequence, b.total, b.typed)
    ):
        raise ValueError("An established plan count or capture sequence changed")
    pa, pb = a.hashes[Binding.PENDING_ACTION], b.hashes[Binding.PENDING_ACTION]
    if a.phase == b.phase:
        if a.cursor == b.cursor and pa == pb:
            return EvidenceKind.NONE
        if a.phase in (Phase.APPLYING, Phase.FINAL_PURGING):
            if pa == ZERO and pb != ZERO and a.cursor == b.cursor:
                return EvidenceKind.NONE
            if pa != ZERO and pb == ZERO and b.cursor == a.cursor + 1:
                return EvidenceKind.ACTION
        raise ValueError("Not one pending/publication/completion step")
    if a.cursor != b.cursor:
        raise ValueError("A phase change cannot also advance an action")
    if b.phase == Phase.CANCELLED and a.phase <= Phase.BACKUP_VERIFIED:
        return EvidenceKind.NONE
    ordinary = {
        Phase.PREPARING: Phase.CAPTURED,
        Phase.CAPTURED: Phase.BACKUP_VERIFIED,
        Phase.BACKUP_VERIFIED: Phase.AUTHORIZED,
        Phase.DATA_VERIFIED: Phase.FINAL_PURGE_READY,
    }
    if ordinary.get(a.phase) == b.phase:
        return EvidenceKind.NONE
    if a.phase == Phase.AUTHORIZED and (
        (a.typed and b.phase == Phase.APPLYING and pb != ZERO)
        or (not a.typed and b.phase == Phase.DATA_VERIFIED)
    ):
        return EvidenceKind.NONE
    if (
        a.phase == Phase.APPLYING
        and b.phase == Phase.DATA_VERIFIED
        and pa == ZERO
        and a.cursor == a.typed
    ):
        return EvidenceKind.NONE
    if a.phase == Phase.FINAL_PURGE_READY and b.phase == Phase.FINAL_PURGING and pb != ZERO:
        return EvidenceKind.CAPSULE
    if (
        a.phase == Phase.FINAL_PURGING
        and b.phase == Phase.TERMINAL_SEALED
        and pa == ZERO
        and a.cursor == a.total
    ):
        return EvidenceKind.NONE
    raise ValueError("Unsupported phase transition")


def transition(previous: Record, following: Record, evidence: Evidence | None = None) -> None:
    required = chain(previous, following)
    if evidence is not None and (
        not isinstance(evidence.kind, EvidenceKind)
        or type(evidence.digest) is not bytes
        or len(evidence.digest) != 32
    ):
        raise ValueError("Malformed verification evidence")
    if required == EvidenceKind.NONE:
        if evidence is not None and evidence != Evidence(EvidenceKind.NONE):
            raise ValueError("Unexpected evidence for this transition")
        return
    binding = (
        Binding.PENDING_ACTION if required == EvidenceKind.ACTION else Binding.EXPECTED_CAPSULE
    )
    if evidence != Evidence(required, previous.hashes[binding]):
        raise ValueError("Independent completion/capsule verification is required")


class PairState(IntEnum):
    EMPTY = 1
    CHAIN = 2
    TERMINAL_MIRROR = 3
    SINGLE = 4
    CORRUPT = 5
    CONFLICT = 6


def classify_pair(first: bytes | None, second: bytes | None) -> tuple[PairState, int | None]:
    """Inspect supplied bytes only: no I/O, durability or mutation permission.

    None is exact absence supplied by a trusted reader; a failed read must never
    be represented as None. A surviving valid single slot is inspection only.
    """
    records: list[Record | None] = []
    for data in (first, second):
        if data is None:
            records.append(None)
        else:
            try:
                records.append(decode(data))
            except (ValueError, TypeError):
                return PairState.CORRUPT, None
    a, b = records
    if a is None and b is None:
        return PairState.EMPTY, None
    if a is None or b is None:
        return PairState.SINGLE, 0 if a is not None else 1
    if a.generation == b.generation:
        if a.phase == Phase.TERMINAL_SEALED and first == second:
            return PairState.TERMINAL_MIRROR, 0
        return PairState.CONFLICT, None
    previous, following, selected = (b, a, 0) if a.generation > b.generation else (a, b, 1)
    try:
        chain(previous, following)
    except (ValueError, TypeError):
        return PairState.CONFLICT, None
    return PairState.CHAIN, selected
