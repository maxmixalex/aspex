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

from migration.msc_v2_records import RawSlot, component
from migration.removal_protocol import Binding, Record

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


def inventory_digest(members: Sequence[Member], absent: frozenset[int] = frozenset()) -> bytes:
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
    return digest.digest()


def encode(members: Sequence[Member]) -> bytes:
    validate(members)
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


def actions(members: Sequence[Member]) -> tuple[bytes, ...]:
    validate(members)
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
        before = inventory_digest(members, absent)
        absent = absent | {i}
        after = inventory_digest(members, absent)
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
