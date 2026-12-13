"""Canonical retained-tree metadata; no capture or mutation authority."""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Sequence
from dataclasses import dataclass

from finalizer.inventory_plan import EOF_CLUSTER, Member, slot_bytes, validate
from migration.msc_v2_records import (
    LFN_OFFSETS,
    UNRESOLVED_LFN,
    VALID_LFN,
    RawSlot,
    component,
    derive_lfn,
    short_alias,
    u32,
)

TREE_ROOT = 0xFFFFFFFF
ZERO_SLOT = RawSlot(0, 0, 0, 0, bytes(32))


@dataclass(frozen=True)
class TreeMember:
    parent_index: int
    member: Member
    dot: RawSlot = ZERO_SLOT
    dotdot: RawSlot = ZERO_SLOT

    @property
    def directory(self) -> bool:
        return bool(self.member.slots and self.member.slots[0].raw[11] & 0x10)


def first_cluster(raw: bytes) -> int:
    return int.from_bytes(raw[20:22], "little") << 16 | int.from_bytes(raw[26:28], "little")


def _opaque(slots: tuple[bytes, ...], reason: str) -> bool:
    if reason != "lfn-length-or-embedded-padding" or not slots:
        return False
    units = [struct.unpack_from("<H", raw, at)[0] for raw in slots for at in LFN_OFFSETS]
    if 0 in units:
        end = units.index(0)
        if any(unit != 0xFFFF for unit in units[end + 1 :]):
            return False
        units = units[:end]
    forbidden = {ord(c) for c in '"*/:<>?\\|'}
    return (
        0xFFFF in units
        and 1 <= len(units) <= 255
        and (len(units) + 12) // 13 == len(slots)
        and all(unit >= 32 and unit not in forbidden for unit in units)
        and units[-1] not in (32, 46)
    )


def _names(m: Member, *, directory: bool) -> tuple[bytes, bytes]:
    alias = short_alias(m.slots[0].raw, directory=directory)
    raw_lfn = tuple(slot.raw for slot in m.slots[1:])
    status, long_name, reason = derive_lfn(m.slots[0].raw, raw_lfn)
    if status == UNRESOLVED_LFN and not _opaque(raw_lfn, reason):
        raise ValueError("Malformed retained long-name identity")
    selected = long_name if status == VALID_LFN else alias
    if m.name != selected:
        raise ValueError("Retained name differs from exact native classification")
    return selected, alias


def _fold(name: bytes) -> bytes:
    units = struct.unpack("<" + "H" * (len(name) // 2), name)
    return b"".join(struct.pack("<H", u - 32 if 97 <= u <= 122 else u) for u in units)


def _token(slot: RawSlot) -> bool:
    return (
        0 < slot.token_low <= 0xFFFFFFFF
        and 0 <= slot.token_high < 4096
        and not slot.token_high % 32
    )


def _directory_member(m: Member) -> None:
    if (
        not component(m.name)
        or m.size
        or len(m.sha256) != 32
        or not any(m.sha256)
        or not 1 <= len(m.slots) <= 21
        or not 1 <= len(m.links) <= 65534
    ):
        raise ValueError("Complete bounded retained directory required")
    sfn = m.slots[0]
    if (
        len(sfn.raw) != 32
        or sfn.role != 1
        or sfn.raw[0] in (0, 0xE5)
        or not sfn.raw[11] & 0x10
        or sfn.raw[11] & 0xC8
        or u32(sfn.raw, 28)
        or first_cluster(sfn.raw) != m.links[0][0]
    ):
        raise ValueError("Directory SFN differs")
    for i, slot in enumerate(m.slots):
        if (
            slot.index != sfn.index - i
            or not 0 <= slot.index < 65536
            or len(slot.raw) != 32
            or not _token(slot)
            or (i and (slot.role != 2 or slot.raw[11] != 15))
        ):
            raise ValueError("Directory raw slot closure differs")
    for i, (cluster, nxt) in enumerate(m.links):
        if not 2 <= cluster < 65536 or nxt != (
            m.links[i + 1][0] if i + 1 < len(m.links) else EOF_CLUSTER
        ):
            raise ValueError("Complete retained directory chain required")


def _dot(slot: RawSlot, index: int, first: int) -> None:
    raw = slot.raw
    if (
        slot.index != index
        or slot.role != 1
        or not _token(slot)
        or len(raw) != 32
        or raw[:11] != (b".." if index else b".").ljust(11, b" ")
        or raw[11] != 0x10
        or u32(raw, 28)
        or first_cluster(raw) != first
    ):
        raise ValueError("Exact retained dot/dotdot identity required")


def directory_digest(revision: int, first: int, parent: int, slots: Sequence[RawSlot]) -> bytes:
    if (
        revision not in (17818, 19148)
        or not 2 <= first < 65536
        or (parent and not 2 <= parent < 65536)
        or first == parent
        or not 3 <= len(slots) <= 65536
    ):
        raise ValueError("Bounded actual directory census required")
    _dot(slots[0], 0, first)
    _dot(slots[1], 1, parent)
    digest = hashlib.sha256(b"AXDIRS01" + struct.pack("<3I", revision, first, parent))
    for i, slot in enumerate(slots):
        if (
            len(slot.raw) != 32
            or slot.index != i
            or not _token(slot)
            or (not slot.raw[0]) != (i + 1 == len(slots))
        ):
            raise ValueError("Every actual raw slot through first EOF required")
        digest.update(struct.pack("<3I", slot.index, slot.token_low, slot.token_high) + slot.raw)
    digest.update(struct.pack("<I", len(slots) - 1))
    return digest.digest()


def validate_tree(roots: Sequence[Member], tree: Sequence[TreeMember]) -> None:
    validate(roots)
    if not tree or len(roots) + len(tree) > 256:
        raise ValueError("Combined native retained member budget")
    depths: list[int] = []
    entries: list[tuple[int, Member, tuple[bytes, bytes], tuple[RawSlot, ...]]] = []
    for m in roots:
        if (
            not 0 <= m.slots[-1].index <= m.slots[0].index < 65536
            or len(m.links) > 65534
            or any(not _token(s) for s in m.slots)
        ):
            raise ValueError("Root slot exceeds native tree scan bound")
        entries.append((TREE_ROOT, m, _names(m, directory=False), ()))
    for i, t in enumerate(tree):
        m = t.member
        if not m.slots or len(m.slots[0].raw) != 32:
            raise ValueError("Retained tree SFN missing")
        if t.directory:
            _directory_member(m)
        else:
            m.validate()
        if (
            not 0 <= m.slots[-1].index <= m.slots[0].index < 65536
            or len(m.links) > 65534
            or any(not _token(s) for s in m.slots)
        ):
            raise ValueError("Tree slot exceeds native scan bound")
        if t.parent_index == TREE_ROOT:
            if not t.directory:
                raise ValueError("Root tree entries are directories only")
            parent_cluster, depth = 0, 1
        else:
            if (
                not 0 <= t.parent_index < i
                or not tree[t.parent_index].directory
                or m.slots[-1].index < 2
            ):
                raise ValueError("Tree parent topology or child slot differs")
            parent_cluster = first_cluster(tree[t.parent_index].member.slots[0].raw)
            depth = depths[t.parent_index] + int(t.directory)
        if depth > 4:
            raise ValueError("Retained directory depth exceeds four")
        depths.append(depth)
        extra: tuple[RawSlot, ...]
        if t.directory:
            _dot(t.dot, 0, first_cluster(m.slots[0].raw))
            _dot(t.dotdot, 1, parent_cluster)
            extra = (t.dot, t.dotdot)
        else:
            if t.dot != ZERO_SLOT or t.dotdot != ZERO_SLOT:
                raise ValueError("Ordinary retained file has directory dots")
            extra = ()
        entries.append((t.parent_index, m, _names(m, directory=t.directory), extra))
    tokens: set[tuple[int, int]] = set()
    clusters: set[int] = set()
    for i, (parent, m, names, dots) in enumerate(entries):
        for other_parent, other, other_names, _ in entries[:i]:
            if parent == other_parent:
                if (
                    m.slots[-1].index <= other.slots[0].index
                    and other.slots[-1].index <= m.slots[0].index
                ):
                    raise ValueError("Overlapping raw slots in one retained scope")
                if {_fold(n) for n in names} & {_fold(n) for n in other_names}:
                    raise ValueError("Ambiguous retained name or short alias")
        for slot in (*m.slots, *dots):
            if slot.token in tokens:
                raise ValueError("Duplicate physical token across retained tree")
            tokens.add(slot.token)
        for cluster, _ in m.links:
            if cluster in clusters:
                raise ValueError("Root/tree chains cross-link or cycle")
            clusters.add(cluster)


def _member_bytes(m: Member) -> bytes:
    return (
        struct.pack("<I", len(m.name) // 2)
        + m.name
        + struct.pack("<2I", m.size, len(m.slots))
        + b"".join(slot_bytes(slot) for slot in m.slots)
        + struct.pack("<I", len(m.links))
        + b"".join(struct.pack("<2I", *link) for link in m.links)
        + m.sha256
    )


def tree_digest(roots: Sequence[Member], tree: Sequence[TreeMember]) -> bytes:
    validate_tree(roots, tree)
    digest = hashlib.sha256(b"AXTREE01" + struct.pack("<2I", len(roots), len(tree)))
    for m in roots:
        digest.update(_member_bytes(m))
    for t in tree:
        digest.update(struct.pack("<I", t.parent_index) + _member_bytes(t.member))
        if t.directory:
            for slot in (t.dot, t.dotdot):
                digest.update(
                    struct.pack("<3I", slot.index, slot.token_low, slot.token_high) + slot.raw
                )
    return digest.digest()
