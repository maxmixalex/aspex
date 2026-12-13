"""Canonical resident inventory/capsule bytes from independently verified capture.

This codec neither captures a device nor grants backup, mutation or restoration
permission. Opaque long names retain every raw LFN byte and use only the exact
validated SFN for the native read-only lookup.
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from migration.msc_v2_records import RawSlot, component
from migration.removal_protocol import Binding, Record

if TYPE_CHECKING:
    from finalizer.inventory_tree import TreeMember

EOF_CLUSTER = 0xF0305008
RESOURCE_NAMES = (
    "AXRTSTG.bin",
    "AXRT0.bin",
    "AXRT1.bin",
    "AXRJ0.dat",
    "AXRJ1.dat",
    "ASPEXUSB.DAT",
    "AX3MIG0.DAT",
    "AX3MIG1.DAT",
    "AXMI0.dat",
    "AXMI1.dat",
    "AXMH0.axf",
    "AXMH1.axf",
)


@dataclass(frozen=True)
class Member:
    name: bytes
    size: int
    slots: tuple[RawSlot, ...]
    links: tuple[tuple[int, int], ...]
    sha256: bytes

    def validate(self) -> None:
        if (
            not component(self.name)
            or len(self.sha256) != 32
            or not any(self.sha256)
            or not 0 <= self.size <= 0x7FFFFFFF
            or not 1 <= len(self.slots) <= 21
        ):
            raise ValueError("Complete bounded native member required")
        sfn = self.slots[0]
        if (
            sfn.role != 1
            or len(sfn.raw) != 32
            or sfn.raw[0] in (0, 0xE5)
            or sfn.raw[11] & 0xD8
            or int.from_bytes(sfn.raw[28:32], "little") != self.size
        ):
            raise ValueError("Member SFN identity differs")
        for i, slot in enumerate(self.slots):
            if (
                slot.index != sfn.index - i
                or not slot.token_low
                or not 0 <= slot.token_high < 4096
                or slot.token_high % 32
                or len(slot.raw) != 32
                or (i and (slot.role != 2 or slot.raw[11] != 15))
            ):
                raise ValueError("Complete native slot identity differs")
        first = int.from_bytes(sfn.raw[20:22], "little") << 16 | int.from_bytes(
            sfn.raw[26:28], "little"
        )
        if first != (self.links[0][0] if self.links else 0) or (self.size and not self.links):
            raise ValueError("Member first cluster differs")
        for i, (cluster, nxt) in enumerate(self.links):
            if not 2 <= cluster < 65536 or nxt != (
                self.links[i + 1][0] if i + 1 < len(self.links) else EOF_CLUSTER
            ):
                raise ValueError("Complete ordered original chain required")


def slot_bytes(slot: RawSlot) -> bytes:
    return struct.pack("<4I", slot.index, slot.role, slot.token_low, slot.token_high) + slot.raw


def chain_digest(member: Member) -> bytes:
    member.validate()
    return hashlib.sha256(
        b"AXCHAIN1"
        + struct.pack("<I", len(member.links))
        + b"".join(struct.pack("<2I", *link) for link in member.links)
    ).digest()


def validate(members: Sequence[Member]) -> None:
    if not 0 < len(members) <= 256:
        raise ValueError("Native member budget")
    names = set()
    slots = set()
    clusters = set()
    last = -1
    for member in members:
        member.validate()
        if member.name in names or member.slots[-1].index <= last:
            raise ValueError("Ambiguous member name or slot order")
        names.add(member.name)
        last = member.slots[0].index
        for slot in member.slots:
            if slot.token in slots:
                raise ValueError("Duplicate physical slot token")
            slots.add(slot.token)
        for cluster, _ in member.links:
            if cluster in clusters:
                raise ValueError("Overlapping original file chains")
            clusters.add(cluster)


def inventory_digest(
    members: Sequence[Member],
    absent: frozenset[int] = frozenset(),
    *,
    tree: Sequence[TreeMember] = (),
) -> bytes:
    validate(members)
    if not absent <= set(range(len(members))):
        raise ValueError("Invalid absent set")
    digest = hashlib.sha256(b"AXINV001" + struct.pack("<I", len(members) - len(absent)))
    for i, m in enumerate(members):
        if i in absent:
            continue
        digest.update(
            struct.pack("<I", len(m.name) // 2) + m.name + struct.pack("<2I", m.size, len(m.slots))
        )
        for slot in m.slots:
            digest.update(slot_bytes(slot))
        digest.update(chain_digest(m))
        digest.update(m.sha256)
    if tree:
        from finalizer.inventory_tree import tree_digest

        return hashlib.sha256(b"AXINV002" + digest.digest() + tree_digest(members, tree)).digest()
    return digest.digest()


def encode(members: Sequence[Member], *, tree: Sequence[TreeMember] = ()) -> bytes:
    validate(members)
    if tree:
        return _encode_tree(members, tree)
    data = bytearray(64 + 64 * len(members))
    struct.pack_into("<8s6I", data, 0, b"AXFPLN01", 1, 0, len(members), 64, 1, 0)
    data[32:64] = inventory_digest(members)
    for i, m in enumerate(members):
        name = len(data)
        data.extend(m.name)
        data.extend(bytes(-len(data) % 4))
        slots = len(data)
        for slot in m.slots:
            data.extend(slot_bytes(slot))
        links = len(data)
        for link in m.links:
            data.extend(struct.pack("<2I", *link))
        struct.pack_into(
            "<8I",
            data,
            64 + 64 * i,
            name,
            len(m.name) // 2,
            m.size,
            slots,
            len(m.slots),
            links,
            len(m.links),
            0,
        )
        data[96 + 64 * i : 128 + 64 * i] = m.sha256
    struct.pack_into("<I", data, 12, len(data))
    return bytes(data)


def actions(members: Sequence[Member], *, tree: Sequence[TreeMember] = ()) -> tuple[bytes, ...]:
    validate(members)
    if tree:
        from finalizer.inventory_tree import validate_tree

        validate_tree(members, tree)
    absent: frozenset[int] = frozenset()
    result: list[bytes] = []
    # The separately backed-up archive container is usually the largest
    # resource. Removing it first preserves every complete inventory proof
    # while avoiding repeated reads of its contents in later actions.
    ordered = sorted(
        enumerate(members),
        key=lambda row: (row[1].name != "ASPEXUSB.DAT".encode("utf-16le"), row[0]),
    )
    for i, m in ordered:
        if m.name not in {name.encode("utf-16le") for name in RESOURCE_NAMES}:
            continue
        before = inventory_digest(members, absent, tree=tree)
        absent = absent | {i}
        after = inventory_digest(members, absent, tree=tree)
        sfn = m.slots[0]
        wire = bytearray(320)
        struct.pack_into(
            "<8s6I",
            wire,
            0,
            b"AXPURGE1",
            len(result),
            m.size,
            sfn.index,
            sfn.token_low,
            sfn.token_high,
            m.links[0][0] if m.links else 0,
        )
        wire[32:64] = sfn.raw
        wire[64:96] = m.sha256
        wire[96:128] = chain_digest(m)
        wire[128:160] = before
        wire[160:192] = after
        struct.pack_into("<I", wire, 192, len(m.name))
        wire[196 : 196 + len(m.name)] = m.name
        result.append(bytes(wire))
    if not result:
        raise ValueError("No exact platform resource action remains")
    return tuple(result)


def _append_member(data: bytearray, offset: int, m: Member) -> None:
    name = len(data)
    data.extend(m.name)
    data.extend(bytes(-len(data) % 4))
    slots = len(data)
    for slot in m.slots:
        data.extend(slot_bytes(slot))
    links = len(data)
    for link in m.links:
        data.extend(struct.pack("<2I", *link))
    struct.pack_into(
        "<8I",
        data,
        offset,
        name,
        len(m.name) // 2,
        m.size,
        slots,
        len(m.slots),
        links,
        len(m.links),
        0,
    )
    data[offset + 32 : offset + 64] = m.sha256


def _encode_tree(members: Sequence[Member], tree: Sequence[TreeMember]) -> bytes:
    from finalizer.inventory_tree import validate_tree

    validate_tree(members, tree)
    data = bytearray(encode(members))
    tree_offset = len(data)
    data.extend(struct.pack("<4I", len(tree), 176, 0, 0))
    data.extend(bytes(176 * len(tree)))
    for i, t in enumerate(tree):
        offset = tree_offset + 16 + 176 * i
        _append_member(data, offset, t.member)
        struct.pack_into("<4I", data, offset + 64, t.parent_index, 2 if t.directory else 1, 0, 0)
        data[offset + 80 : offset + 128] = slot_bytes(t.dot)
        data[offset + 128 : offset + 176] = slot_bytes(t.dotdot)
    struct.pack_into("<8s6I", data, 0, b"AXFPLN02", 2, len(data), len(members), 64, 1, tree_offset)
    data[32:64] = inventory_digest(members, tree=tree)
    return bytes(data)


def decode(data: bytes) -> tuple[tuple[Member, ...], tuple[TreeMember, ...]]:
    """Decode only the canonical complete plan, preserving the v1 byte contract."""
    from finalizer.inventory_tree import TreeMember

    if len(data) < 64:
        raise ValueError("Truncated native inventory plan")
    magic, version, length, count, table, flags, tree_offset = struct.unpack_from("<8s6I", data)
    if (
        (magic, version) not in ((b"AXFPLN01", 1), (b"AXFPLN02", 2))
        or length != len(data)
        or not 1 <= count <= 256
        or table != 64
        or flags != 1
        or (version == 1 and tree_offset)
    ):
        raise ValueError("Native plan header or version differs")

    def extent(offset: int, size: int) -> bytes:
        if not 0 <= offset <= len(data) or size > len(data) - offset:
            raise ValueError("Native plan extent escapes immutable bytes")
        return data[offset : offset + size]

    def raw_slot(raw: bytes) -> RawSlot:
        if len(raw) != 48:
            raise ValueError("Truncated raw slot")
        index, role, low, high = struct.unpack_from("<4I", raw)
        return RawSlot(index, role, low, high, raw[16:])

    def read_member(offset: int, cursor: int) -> tuple[Member, int]:
        descriptor = extent(offset, 64)
        name, units, size, slots, slot_count, links, link_count, reserved = struct.unpack_from(
            "<8I", descriptor
        )
        if (
            name != cursor
            or not 1 <= units <= 255
            or not 1 <= slot_count <= 21
            or link_count > 65534
            or reserved
        ):
            raise ValueError("Member descriptor is not bounded and contiguous")
        selected = extent(cursor, units * 2)
        cursor += units * 2
        padding = -cursor % 4
        if any(extent(cursor, padding)):
            raise ValueError("Nonzero member name padding")
        cursor += padding
        if slots != cursor:
            raise ValueError("Member slot extent is not contiguous")
        raw = extent(cursor, 48 * slot_count)
        observations = tuple(raw_slot(raw[i : i + 48]) for i in range(0, len(raw), 48))
        cursor += len(raw)
        if links != cursor:
            raise ValueError("Member chain extent is not contiguous")
        raw = extent(cursor, 8 * link_count)
        chain = tuple(struct.unpack_from("<2I", raw, i) for i in range(0, len(raw), 8))
        cursor += len(raw)
        return Member(selected, size, observations, chain, descriptor[32:64]), cursor

    roots: list[Member] = []
    cursor = 64 + count * 64
    extent(64, count * 64)
    for i in range(count):
        member, cursor = read_member(64 + 64 * i, cursor)
        roots.append(member)
    tree: list[TreeMember] = []
    if version == 2:
        if cursor != tree_offset:
            raise ValueError("Tree tail does not follow all root member bytes")
        tree_count, entry_bytes, reserved0, reserved1 = struct.unpack("<4I", extent(cursor, 16))
        if not 1 <= tree_count <= 256 - count or entry_bytes != 176 or reserved0 or reserved1:
            raise ValueError("Bounded retained tree table required")
        cursor += 16 + tree_count * 176
        extent(tree_offset + 16, tree_count * 176)
        for i in range(tree_count):
            offset = tree_offset + 16 + 176 * i
            member, cursor = read_member(offset, cursor)
            parent, kind, reserved0, reserved1 = struct.unpack("<4I", extent(offset + 64, 16))
            item = TreeMember(
                parent,
                member,
                raw_slot(extent(offset + 80, 48)),
                raw_slot(extent(offset + 128, 48)),
            )
            if kind != (2 if item.directory else 1) or reserved0 or reserved1:
                raise ValueError("Tree kind or reserved flags differ")
            tree.append(item)
    if cursor != len(data) or encode(roots, tree=tree) != data:
        raise ValueError("Noncanonical native plan bytes or digest")
    return tuple(roots), tuple(tree)


def capsule(record: Record, action_wires: Sequence[bytes]) -> bytes:
    if len(action_wires) != record.total or any(len(a) != 320 for a in action_wires):
        raise ValueError("Resource action extent differs")
    data = bytearray(256)
    struct.pack_into(
        "<8s2I", data, 0, b"AXUPURG1", 256 + 320 * len(action_wires), len(action_wires)
    )
    data[16:32] = record.transaction
    for i, binding in enumerate(
        (
            Binding.PLAN,
            Binding.NATIVE_CAPTURE,
            Binding.BACKUP_RECEIPT,
            Binding.ACTIVE_IDENTITY,
            Binding.FINALIZER_IMAGE,
            Binding.ORIGINAL_IMAGE,
            Binding.TERMINAL_INVENTORY,
        )
    ):
        data[32 + 32 * i : 64 + 32 * i] = record.hashes[binding]
    return bytes(data) + b"".join(action_wires)
