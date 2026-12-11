"""Bounded depth-first directory state for the format4 archive consumer."""

from __future__ import annotations

from dataclasses import dataclass, field

from migration.msc_tree_records import (
    DirectoryDigest,
    TreeScope,
    decode_tree_end,
    decode_tree_scope,
)
from migration.msc_v2_records import Identity, RawSlot


def _fold(data: bytes) -> bytes:
    result = bytearray(data)
    for at in range(0, len(result), 2):
        if result[at + 1] == 0 and 97 <= result[at] <= 122:
            result[at] -= 32
    return bytes(result)


@dataclass
class _Scope:
    record: TreeScope
    before: DirectoryDigest
    after: DirectoryDigest
    identity: Identity | None
    slots: dict[int, RawSlot] = field(default_factory=dict)
    names: set[bytes] = field(default_factory=set)
    members: int = 0
    last_slot: int = -1
    after_started: bool = False


class TreeStream:
    def __init__(self, revision: int) -> None:
        self.revision = revision
        self.stack: list[_Scope] = []
        self.pending: Identity | None = None
        self.ids: set[int] = set()
        self.clusters: set[int] = set()
        self.root: TreeScope | None = None
        self.root_end: bytes | None = None

    @property
    def current(self) -> _Scope:
        if not self.stack:
            raise ValueError("Tree frame has no actual open directory scope")
        return self.stack[-1]

    def begin(self, data: bytes) -> TreeScope:
        if self.root is not None and not self.stack:
            raise ValueError("Tree archive attempts another root scope")
        parent = self.current.record if self.stack else None
        record = decode_tree_scope(
            data, revision=self.revision, parent=parent, identity=self.pending
        )
        if (
            record.scope_id in self.ids
            or any(node.record.descriptor == record.descriptor for node in self.stack)
            or (record.first_cluster and record.first_cluster in self.clusters)
        ):
            raise ValueError("Repeated tree scope, live directory descriptor or first cluster")
        self.ids.add(record.scope_id)
        if record.first_cluster:
            self.clusters.add(record.first_cluster)
        self.stack.append(
            _Scope(
                record,
                DirectoryDigest(record, self.revision),
                DirectoryDigest(record, self.revision),
                self.pending,
            )
        )
        self.pending = None
        if parent is None:
            self.root = record
        return record

    def raw(self, data: bytes, *, after: bool) -> None:
        scope = self.current
        if self.pending is not None:
            raise ValueError("Child identity must be followed by its own scope")
        if after:
            if not scope.before.ended or scope.members != scope.before.members:
                raise ValueError("Directory reread precedes complete native member capture")
            scope.after_started = True
            slot = scope.after.add(data)
            old = scope.slots.get(slot.index)
            if old is None or (slot.token, slot.raw) != (old.token, old.raw):
                raise ValueError("Directory raw slot changed across content capture")
        else:
            if scope.after_started:
                raise ValueError("Directory initial raw records follow its reread")
            slot = scope.before.add(data)
            scope.slots[slot.index] = slot

    def ready(self) -> None:
        if self.pending is not None or not self.current.before.ended or self.current.after_started:
            raise ValueError("Native member lies outside the complete initial directory census")

    def member(self, identity: Identity, *, directory: bool) -> None:
        self.ready()
        scope = self.current
        if bool(identity.attributes & 0x10) != directory or identity.attributes & 0xC8:
            raise ValueError("Native member kind differs from its raw attributes")
        if directory and identity.size:
            raise ValueError("Native directory identity has a file payload extent")
        if scope.members >= scope.before.members:
            raise ValueError("Native member exceeds the complete raw directory census")
        if identity.sfn_slot <= scope.last_slot:
            raise ValueError("Native directory enumeration repeats or reverses its raw SFN slot")
        for slot in identity.slots:
            original = scope.slots.get(slot.index)
            if original is None or (original.token, original.raw) != (slot.token, slot.raw):
                raise ValueError("Member identity differs from its captured directory raw slots")
        names = {_fold(name) for name in (identity.alias_name, identity.long_name) if name}
        if names & scope.names:
            raise ValueError("Directory has ambiguous long-name or SFN aliases")
        scope.names.update(names)
        scope.members += 1
        scope.last_slot = identity.sfn_slot
        if directory:
            self.pending = identity

    def end(self, data: bytes) -> dict[str, object] | None:
        scope = self.current
        if self.pending is not None:
            raise ValueError("Tree closes before its pending child scope")
        decode_tree_end(
            data,
            scope.record,
            scope.members,
            max(scope.last_slot, 0),
            scope.before,
            scope.after,
        )
        self.stack.pop()
        if scope.identity is None:
            self.root_end = bytes(data)
            return None
        identity = scope.identity
        return {
            "index": identity.ordinal,
            "kind": "directory",
            "attributes": identity.attributes,
            "bytes": 0,
            **identity.manifest(),
            "scope_id": scope.record.parent_id,
            "child_scope_id": scope.record.scope_id,
            "directory_scope_hex": scope.record.raw.hex(),
            "directory_end_hex": data.hex(),
            "first_cluster": scope.record.first_cluster,
            "parent_cluster": scope.record.parent_cluster,
            "sha256": scope.before.digest().hex(),
            "directory_digest_format": "AXDIRS01",
            "raw_slot_count": scope.before.count,
            "raw_directory_end_proven": True,
            "enumeration_completion": "original-findnext-sentinel",
            "content_binding": "native-directory-scope-and-equal-raw-reread",
            "conversion_authorized": False,
            "deletion_authorized": False,
        }
