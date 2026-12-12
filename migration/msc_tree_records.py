"""Bounded tree-archive records. Parsing these bytes never authorizes deletion."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from migration.msc_format import SUPPORTED_REVISIONS
from migration.msc_v2_records import DIRECTORY_END, Identity, RawSlot, u32

SCOPE_BYTES = 320
EMPTY_BYTES = 384
END_BYTES = 144
RAW_BYTES = 44
MAX_DEPTH = 4
MAX_SLOTS = 65536
ROOT_PARENT = 0xFFFFFFFF


def cluster(raw: bytes) -> int:
    return int.from_bytes(raw[20:22], "little") << 16 | int.from_bytes(raw[26:28], "little")


def _dot(data: bytes, index: int, expected: int) -> None:
    slot, role, low, high = struct.unpack_from("<4I", data)
    raw = data[16:]
    if (
        len(data) != 48
        or (slot, role) != (index, 1)
        or not low | high
        or high & 0x80000000
        or raw[:11] != (b".." if index else b".").ljust(11, b" ")
        or raw[11] != 0x10
        or u32(raw, 28)
        or cluster(raw) != expected
    ):
        raise ValueError("Directory dot identity does not bind its actual parent")


@dataclass(frozen=True)
class TreeScope:
    raw: bytes
    scope_id: int
    parent_id: int
    depth: int
    descriptor: int
    first_cluster: int
    parent_cluster: int

    @property
    def sha256(self) -> bytes:
        return hashlib.sha256(self.raw).digest()

    @property
    def snapshot(self) -> bytes:
        return self.raw[104:268]

    @property
    def dots(self) -> bytes:
        return self.raw[172:268]


def decode_tree_scope(
    data: bytes,
    *,
    revision: int,
    parent: TreeScope | None = None,
    identity: Identity | None = None,
) -> TreeScope:
    if (
        revision not in SUPPORTED_REVISIONS
        or len(data) != SCOPE_BYTES
        or data[:8] != b"AXTREE04"
        or struct.unpack_from("<2I", data, 8) != (SCOPE_BYTES, revision)
        or data[312:316] != b"*.*\0"
        or any(data[316:])
    ):
        raise ValueError("Tree scope header, target revision or pattern differs")
    scope_id, parent_id, depth, descriptor, first, above = struct.unpack_from("<6I", data, 16)
    if not 2 <= descriptor < 8 or depth > MAX_DEPTH:
        raise ValueError("Tree directory descriptor or depth is outside the native bound")
    snapshot = data[104:268]
    phase, target, thread, owner, actual_first, actual_parent = struct.unpack_from("<6I", snapshot)
    cwd, handle = snapshot[24:68], data[268:312]
    if (
        (phase, target, actual_first, actual_parent) != (4, revision, first, above)
        or thread != 0xA3C4
        or owner != thread
        or cwd[0] != 1
        or cwd[1] & 0x80
        or u32(cwd, 4) != first
        or handle[0] != 1
        or handle[1] & 0x80
        or handle[2] != 0x11
        or u32(handle, 4) != first
    ):
        raise ValueError("Tree scope lacks its actual Main lease and directory handles")
    if parent is None:
        if (
            identity is not None
            or (scope_id, parent_id, depth, first, above) != (0, ROOT_PARENT, 0, 0, 0)
            or any(data[40:104])
            or any(snapshot[68:])
        ):
            raise ValueError("Root tree scope has a parent or invented dot entries")
    else:
        if (
            identity is None
            or not identity.attributes & 0x10
            or identity.attributes & 0xC8
            or identity.size
            or (scope_id, parent_id, depth, above)
            != (identity.ordinal + 1, parent.scope_id, parent.depth + 1, parent.first_cluster)
            or descriptor == parent.descriptor
            or not 2 <= first < 0x0FFFFFF0
            or first != cluster(identity.slots[0].raw)
            or data[40:72] != identity.sha256
            or data[72:104] != parent.sha256
        ):
            raise ValueError("Child tree scope differs from its exact parent identity")
        _dot(snapshot[68:116], 0, first)
        _dot(snapshot[116:164], 1, above)
    return TreeScope(data, scope_id, parent_id, depth, descriptor, first, above)


@dataclass(frozen=True)
class EmptyScope:
    """Actual cache proof; this type deliberately has no descriptor."""

    raw: bytes
    scope_id: int
    parent_id: int
    depth: int
    first_cluster: int
    parent_cluster: int
    eof_index: int
    chain_count: int

    @property
    def sha256(self) -> bytes:
        return hashlib.sha256(self.raw).digest()

    @property
    def dots(self) -> bytes:
        return self.raw[192:288]

    @property
    def scope_sha256(self) -> bytes:
        return self.raw[288:320]

    @property
    def chain_sha256(self) -> bytes:
        return self.raw[352:384]


def decode_empty_scope(
    data: bytes, *, revision: int, parent: TreeScope, identity: Identity
) -> EmptyScope:
    if (
        revision not in SUPPORTED_REVISIONS
        or len(data) != EMPTY_BYTES
        or data[:8] != b"AXEMPTY4"
        or struct.unpack_from("<2I", data, 8) != (EMPTY_BYTES, revision)
    ):
        raise ValueError("Empty scope header or target revision differs")
    sid, pid, depth, first, above, eof, count, passes = struct.unpack_from("<8I", data, 16)
    proof = data[112:]
    if (
        not identity.attributes & 0x10
        or identity.attributes & 0xC8
        or identity.size
        or (sid, pid, depth, above)
        != (identity.ordinal + 1, parent.scope_id, parent.depth + 1, parent.first_cluster)
        or depth > MAX_DEPTH
        or not 2 <= first < 0x0FFFFFF0
        or first != cluster(identity.slots[0].raw)
        or not 2 <= eof < MAX_SLOTS
        or not 1 <= count <= 65534
        or passes != 2
        or data[48:80] != identity.sha256
        or data[80:112] != parent.sha256
        or struct.unpack_from("<9I", proof)
        != (revision, first, above, eof, passes, count, 0xA3C4, 0xA3C4, 1)
        or proof[36] != 1
        or proof[37] & 0x80
        or u32(proof, 40) != first
        or not any(proof[176:208])
        or proof[176:208] != proof[208:240]
        or not any(proof[240:272])
    ):
        raise ValueError(
            "Empty scope lacks its exact parent, complete chain or closed native proof"
        )
    _dot(proof[80:128], 0, first)
    _dot(proof[128:176], 1, above)
    return EmptyScope(data, sid, pid, depth, first, above, eof, count)


def decode_tree_raw(data: bytes, expected: int) -> RawSlot:
    if len(data) != RAW_BYTES or not 0 <= expected < MAX_SLOTS:
        raise ValueError("Raw directory slot extent exceeds the bounded scope")
    index, low, high = struct.unpack_from("<3I", data)
    if index != expected or not low | high or high & 0x80000000:
        raise ValueError("Raw directory slot order or original token differs")
    return RawSlot(index, 0, low, high, data[12:])


class DirectoryDigest:
    """Stream AXDIRS01 without keeping a directory-sized native scratch buffer."""

    def __init__(self, scope: TreeScope | EmptyScope, revision: int) -> None:
        if revision not in SUPPORTED_REVISIONS or u32(scope.raw, 12) != revision:
            raise ValueError("Directory digest revision differs from its scope")
        self.scope = scope
        self.hash = hashlib.sha256(
            b"AXDIRS01" + struct.pack("<3I", revision, scope.first_cluster, scope.parent_cluster)
        )
        self.count = 0
        self.members = 0
        self.ended = False

    def add(self, data: bytes) -> RawSlot:
        if self.ended:
            raise ValueError("Raw records follow the first actual directory EOF")
        slot = decode_tree_raw(data, self.count)
        if self.scope.first_cluster and self.count < 2:
            at = 48 * self.count
            expected = self.scope.dots[at : at + 48]
            if slot.token != struct.unpack_from("<2I", expected, 8) or slot.raw != expected[16:]:
                raise ValueError("Raw dot records differ from the captured scope")
        if isinstance(self.scope, EmptyScope) and (
            self.count > self.scope.eof_index or (self.count >= 2 and slot.raw[0] not in (0, 0xE5))
        ):
            raise ValueError("Empty scope contains a live member, LFN or excess raw slot")
        if slot.raw[0] == 0:
            if self.scope.first_cluster and self.count < 2:
                raise ValueError("Child directory ended before both dot entries")
            self.ended = True
        elif slot.raw[0] != 0xE5 and slot.raw[11] != 0x0F:
            if slot.raw[11] & 0xC8:
                raise ValueError("Unsupported volume or reserved directory entry")
            if not (self.scope.first_cluster and self.count < 2):
                self.members += 1
        self.hash.update(data)
        self.count += 1
        return slot

    def digest(self) -> bytes:
        if not self.ended:
            raise ValueError("Directory hash lacks the first actual zero-entry EOF")
        result = self.hash.copy()
        result.update(struct.pack("<I", self.count - 1))
        return result.digest()


def decode_tree_end(
    data: bytes,
    scope: TreeScope,
    members: int,
    last_slot: int,
    before: DirectoryDigest,
    after: DirectoryDigest,
) -> None:
    if (
        len(data) != END_BYTES
        or data[:8] != b"AXTEND04"
        or struct.unpack_from("<6I", data, 8)
        != (END_BYTES, scope.scope_id, members, last_slot, DIRECTORY_END & 0xFFFFFFFF, 0)
        or data[32:64] != scope.sha256
        or data[64:96] != before.digest()
        or data[96:128] != after.digest()
        or before.digest() != after.digest()
        or before.count != after.count
        or before.members != members
        or after.members != members
        or struct.unpack_from("<2I", data, 128) != (before.count, 7)
        or any(data[136:])
    ):
        raise ValueError("Tree scope EOF, close, complete raw census or reread differs")


def decode_empty_end(
    data: bytes, scope: EmptyScope, before: DirectoryDigest, after: DirectoryDigest
) -> None:
    if (
        len(data) != END_BYTES
        or data[:8] != b"AXEEND04"
        or struct.unpack_from("<6I", data, 8) != (END_BYTES, scope.scope_id, 0, 0, 2, 1)
        or data[32:64] != scope.sha256
        or data[64:96] != before.digest()
        or data[96:128] != after.digest()
        or before.digest() != scope.scope_sha256
        or after.digest() != scope.scope_sha256
        or before.count != scope.eof_index + 1
        or before.count != after.count
        or before.members
        or after.members
        or struct.unpack_from("<2I", data, 128) != (before.count, 3)
        or any(data[136:])
    ):
        raise ValueError("Empty scope lacks two exact complete raw rereads and closed ownership")
