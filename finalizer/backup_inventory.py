"""Join a verified native v4 archive to actual original-updater logical reads.

The archive supplies native names, scopes, handle bindings and complete directory
censuses. The stopped-OS logical volume supplies the actual complete FAT chains
and a separately saved active container. Neither input alone authorizes removal.
No raw NAND inference, filesystem repair or device write is performed here.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
from dataclasses import dataclass, replace
from pathlib import Path

from finalizer.inventory_plan import Member, encode
from finalizer.inventory_tree import TREE_ROOT, TreeMember, first_cluster
from finalizer.native_volume import Fat16Volume
from migration.msc_archive import verify_backup
from migration.msc_format import canonical_json, hash_file, open_regular, sync_directory
from migration.msc_tree_records import (
    DirectoryDigest,
    EmptyScope,
    TreeScope,
    decode_empty_end,
    decode_empty_scope,
    decode_tree_end,
    decode_tree_scope,
)
from migration.msc_v2_records import OUTER, VALID_LFN, Identity, RawSlot, decode_identity
from tools.json_data import int_value, object_value, str_value

MAX_MEMBERS = 256
MAX_MANIFEST_ROW = 32768
ACTIVE_NAME = "ASPEXUSB.DAT".encode("utf-16le")


@dataclass(frozen=True)
class ArchivedMember:
    row: dict[str, object]
    identity: Identity
    scope_id: int

    @property
    def directory(self) -> bool:
        return self.row["kind"] == "directory"

    @property
    def name(self) -> bytes:
        return (
            self.identity.long_name
            if self.identity.chain_status == VALID_LFN
            else self.identity.alias_name
        )


@dataclass(frozen=True)
class VerifiedBackup:
    root: Path
    receipt_sha256: str
    receipt: dict[str, object]
    revision: int
    members: tuple[ArchivedMember, ...]
    scopes: dict[int, TreeScope | EmptyScope]
    ends: dict[int, bytes]


@dataclass(frozen=True)
class CapturedInventory:
    roots: tuple[Member, ...]
    tree: tuple[TreeMember, ...]
    active_container: Path
    inventory: bytes
    summary: dict[str, object]


def load_backup(backup: Path, receipt_sha256: str) -> VerifiedBackup:
    """Reopen the full existing backup once, then consume its bounded manifest."""
    verified = verify_backup(backup, receipt_sha256)
    return from_verified(backup, receipt_sha256, verified)


def from_verified(backup: Path, receipt_sha256: str, verified: dict[str, object]) -> VerifiedBackup:
    """Parse a complete verification result while the caller holds its archive owner.

    This does not verify or flush payload files again. The caller must retain
    the already verified archive, and continue its fresh ownership checks.
    """
    if verified.get("receipt_sha256") != receipt_sha256:
        raise ValueError("Held archive verification differs from the selected receipt")
    receipt = object_value(verified["receipt"])
    native = object_value(receipt["native"])
    revision = int_value(native.get("firmware_revision", 19148))
    if (
        native.get("schema") != "aspex.msc-native-summary.v4"
        or native.get("opened_handle_to_raw_slot_proven") is not True
        or native.get("raw_directory_end_proven") is not True
        or not 1 <= int_value(native["original_entry_count"]) <= MAX_MEMBERS
    ):
        raise ValueError("Complete handle-bound native v4 archive required")
    root = backup.resolve(strict=True)
    digest = hashlib.sha256()
    members: list[ArchivedMember] = []
    with open_regular(root / "native" / "manifest.jsonl") as stream:
        while line := stream.readline(MAX_MANIFEST_ROW + 1):
            if len(line) > MAX_MANIFEST_ROW or len(members) >= MAX_MEMBERS:
                raise ValueError("Native manifest exceeds the resident inventory bound")
            row = object_value(json.loads(line))
            if canonical_json(row) + b"\n" != line:
                raise ValueError("Native manifest changed after independent readback")
            digest.update(line)
            kind = row.get("kind")
            if kind not in ("directory", "file", "active-container-excluded"):
                raise ValueError("Unknown native inventory member kind")
            identity = decode_identity(
                bytes.fromhex(str_value(row["raw_identity_payload_hex"])),
                directory=kind == "directory",
            )
            if identity.ordinal != int_value(row["index"]):
                raise ValueError("Native member index differs from its immutable identity")
            members.append(ArchivedMember(row, identity, int_value(row["scope_id"])))
    if (
        digest.hexdigest() != native["manifest_sha256"]
        or len(members) != native["original_entry_count"]
        or {m.identity.ordinal for m in members} != set(range(len(members)))
    ):
        raise ValueError("Native manifest hash, count or complete ordinal set differs")
    ordered = tuple(sorted(members, key=lambda m: m.identity.ordinal))
    scopes: dict[int, TreeScope | EmptyScope] = {
        0: decode_tree_scope(
            bytes.fromhex(str_value(native["scope_payload_hex"])), revision=revision
        )
    }
    ends = {0: bytes.fromhex(str_value(native["root_directory_end_hex"]))}
    excluded = 0
    for member in ordered:
        parent = scopes.get(member.scope_id)
        if not isinstance(parent, TreeScope):
            raise TypeError("Native member lacks its earlier nonempty parent scope")
        if member.directory:
            data = bytes.fromhex(str_value(member.row["directory_scope_hex"]))
            scope: TreeScope | EmptyScope
            if member.row.get("empty_directory") is True:
                scope = decode_empty_scope(
                    data, revision=revision, parent=parent, identity=member.identity
                )
            else:
                scope = decode_tree_scope(
                    data, revision=revision, parent=parent, identity=member.identity
                )
            if scope.scope_id in scopes or scope.scope_id != member.row["child_scope_id"]:
                raise ValueError("Duplicate or mismatched native child scope")
            scopes[scope.scope_id] = scope
            ends[scope.scope_id] = bytes.fromhex(str_value(member.row["directory_end_hex"]))
        elif member.row["kind"] == "active-container-excluded":
            if member.scope_id or member.name != ACTIVE_NAME:
                raise ValueError("Only the exact root active backing file may be excluded")
            excluded += 1
    if excluded != 1 or len(scopes) != native["scope_count"]:
        raise ValueError("Native archive has an incomplete tree or active backing identity")
    return VerifiedBackup(root, receipt_sha256, receipt, revision, ordered, scopes, ends)


def _directory(volume: Fat16Volume, backup: VerifiedBackup, scope_id: int) -> tuple[RawSlot, ...]:
    scope = backup.scopes[scope_id]
    slots = volume.directory(scope.first_cluster)
    observed = DirectoryDigest(scope, backup.revision)
    for slot in slots:
        observed.add(struct.pack("<3I", slot.index, slot.token_low, slot.token_high) + slot.raw)
    members = [m for m in backup.members if m.scope_id == scope_id]
    for member in members:
        for expected in member.identity.slots:
            if not 0 <= expected.index < len(slots):
                raise ValueError("Archived member escapes the actual current directory")
            actual = slots[expected.index]
            if (expected.token, expected.raw) != (actual.token, actual.raw):
                raise ValueError("Actual original directory identity differs from the backup")
    if isinstance(scope, EmptyScope):
        decode_empty_end(backup.ends[scope_id], scope, observed, observed)
        chain = volume.chain(scope.first_cluster)
        chain_hash = hashlib.sha256(
            b"AXDCHAIN1"
            + struct.pack("<2I", backup.revision, scope.first_cluster)
            + b"".join(struct.pack("<2I", *link) for link in chain)
        ).digest()
        if len(chain) != scope.chain_count or chain_hash != scope.chain_sha256:
            raise ValueError("Actual empty directory chain differs from its native proof")
    else:
        decode_tree_end(
            backup.ends[scope_id],
            scope,
            len(members),
            max((m.identity.sfn_slot for m in members), default=0),
            observed,
            observed,
        )
    return slots


def _save_active(volume: Fat16Volume, member: ArchivedMember, destination: Path) -> bytes:
    """Save the self-excluded file from the separate, stopped-OS read channel."""
    digest = hashlib.sha256()
    size = 0
    first = first_cluster(member.identity.slots[0].raw)
    with destination.open("xb") as stream:
        for block in volume.chunks(first, member.identity.size):
            if stream.write(block) != len(block):
                raise OSError("Short independent active-container backup write")
            digest.update(block)
            size += len(block)
        stream.flush()
        os.fsync(stream.fileno())
    if size != member.identity.size or hash_file(destination) != (size, digest.hexdigest()):
        raise ValueError("Reopened independent active-container bytes differ")
    return digest.digest()


def capture(
    volume: Fat16Volume,
    backup: VerifiedBackup,
    output: Path,
    *,
    maintenance_source: dict[str, object] | None = None,
) -> CapturedInventory:
    """Bind all retained files and directories before producing any purge plan.

    The caller owns the updater transport and must also finish its drive-table
    recheck. A failed or partial output is never reusable. Even successful output
    remains read-only evidence, not a device execution or removal permit.
    """
    if output.exists():
        raise FileExistsError("Choose a new independent logical-census directory")
    if output.resolve().is_relative_to(backup.root) or backup.root.is_relative_to(output.resolve()):
        raise ValueError("Keep new logical evidence separate from the verified native backup")
    output.mkdir(parents=True, exist_ok=False)
    # Keep at most one bounded raw-directory census in memory, plus two dot
    # identities per child. Full censuses are revalidated against sealed hashes.
    dots = {sid: _directory(volume, backup, sid)[:2] for sid in backup.scopes}
    roots: list[Member] = []
    tree: list[TreeMember] = []
    parents: dict[int, int] = {0: TREE_ROOT}
    active = output / "active-container.dat"
    total_bytes = 0
    for archived in backup.members:
        identity = archived.identity
        first = first_cluster(identity.slots[0].raw)
        links = volume.chain(first)
        if archived.directory:
            sid = int_value(archived.row["child_scope_id"])
            end = backup.ends[sid]
            digest = end[64:96]
            if digest.hex() != archived.row["sha256"]:
                raise ValueError("Native directory manifest digest differs from its sealed scope")
        elif archived.row["kind"] == "active-container-excluded":
            digest = _save_active(volume, archived, active)
        else:
            digest = volume.digest(first, identity.size)
            if digest.hex() != archived.row["sha256"]:
                raise ValueError("Actual original file content differs from the verified backup")
            total_bytes += identity.size
        member = Member(
            archived.name,
            identity.size,
            tuple(slot for slot in identity.slots if slot.role != OUTER),
            links,
            digest,
        )
        if archived.directory:
            child = dots[sid]
            parents[sid] = len(tree)
            tree.append(
                TreeMember(
                    parents[archived.scope_id],
                    member,
                    replace(child[0], role=1),
                    replace(child[1], role=1),
                )
            )
        elif archived.scope_id:
            tree.append(TreeMember(parents[archived.scope_id], member))
        else:
            roots.append(member)
    # Check exact directories again after the content pass; ownership is still
    # held by the caller. Metadata.finish additionally rechecks MBR/BPB/both FATs.
    for sid in backup.scopes:
        _directory(volume, backup, sid)
    wire = encode(roots, tree=tree)
    metadata = volume.finish()
    with (output / "inventory.bin").open("xb") as stream:
        if stream.write(wire) != len(wire):
            raise OSError("Short native inventory publication")
        stream.flush()
        os.fsync(stream.fileno())
    inventory_hash = hashlib.sha256(wire).hexdigest()
    if hash_file(output / "inventory.bin") != (len(wire), inventory_hash):
        raise ValueError("Reopened current native inventory differs")
    summary: dict[str, object] = {
        "schema": "aspex.original-logical-census.v1",
        "revision": backup.revision,
        "backup_receipt_sha256": backup.receipt_sha256,
        "root_files": len(roots),
        "tree_members": len(tree),
        "original_payload_bytes_matched": total_bytes,
        "all_native_directory_censuses_matched": True,
        "inventory_bytes": len(wire),
        "inventory_sha256": inventory_hash,
        "active_container_bytes": active.stat().st_size,
        "active_container_sha256": next(m.sha256.hex() for m in roots if m.name == ACTIVE_NAME),
        "active_container_independently_reopened": True,
        "logical_volume": metadata,
        "device_writes_performed": False,
        "removal_authorized": False,
    }
    if maintenance_source is not None:
        from migration.maintenance_history import source_identity

        summary["maintenance_source"] = source_identity(maintenance_source)
    with (output / "census.json").open("xb") as stream:
        data = canonical_json(summary) + b"\n"
        if stream.write(data) != len(data):
            raise OSError("Short original logical-census receipt write")
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(output)
    return CapturedInventory(tuple(roots), tuple(tree), active, wire, summary)
