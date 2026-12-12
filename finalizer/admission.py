"""Immutable model-finalizer evidence container; its codec grants no permission.

The independent admission builder must reopen the real external backup and
verify its semantics, explicit authorization and copied NAND before packing.
The executable is a separate AXRT artifact; mutable BSS and the enclosing SB
are not folded into its identity. The updater binds the complete outer SB.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from firmware.layout import ImageLayout, image_layout
from migration.removal_protocol import Binding, Phase, Record, decode, encode
from tools.axrt import RuntimeMetadata
from tools.axrt import parse as parse_axrt

HEADER_BYTES = 1024
MAX_PACKAGE = 196608
MAX_RESIDENT = 75 * 4096
RESIDENT_FORMAT = "axrt-image-witness-v1"
SEGMENTS = tuple(Binding(i) for i in (0, 1, 2, 3, 4, 5, 7, 8, 9))


@dataclass(frozen=True)
class Admission:
    ready_record: Record
    segments: dict[Binding, bytes]
    original_bytes: int
    installed_bytes: int
    installed_sha256: str
    source_nand_sha256: str
    code: RuntimeMetadata
    sha256: str
    control_proof: bytes | None


@dataclass(frozen=True)
class ResidentLayout:
    """Physical storage for an unchanged canonical AXFADM01 package.

    Only the immutable AXRT image payload is omitted. Its header, relocation
    table and all independent evidence remain resident; the executable supplies
    the omitted bytes after inverse relocation. These sizes are never wire
    offsets or permission to execute an image.
    """

    canonical_bytes: int
    stored_bytes: int
    image_offset: int
    image_bytes: int
    live_bytes: int
    resident_bytes: int


def resident_layout(admission: Admission, canonical_bytes: int) -> ResidentLayout:
    expected = HEADER_BYTES + sum((len(admission.segments[b]) + 3) & ~3 for b in SEGMENTS)
    if admission.control_proof is not None:
        expected += len(admission.control_proof)
    if canonical_bytes != expected or not HEADER_BYTES <= canonical_bytes <= MAX_PACKAGE:
        raise ValueError("Canonical finalizer package extent")
    code_offset = HEADER_BYTES
    for binding in SEGMENTS:
        if binding == Binding.FINALIZER_IMAGE:
            break
        code_offset += (len(admission.segments[binding]) + 3) & ~3
    image = admission.code["image_bytes"]
    stored = canonical_bytes - image
    live = image + admission.code["bss_bytes"]
    resident = live + ((stored + 7) & ~7)
    if stored < HEADER_BYTES + 64 or resident > MAX_RESIDENT:
        raise ValueError("Compact finalizer resident extent")
    return ResidentLayout(canonical_bytes, stored, code_offset + 64, image, live, resident)


def compact_package(data: bytes) -> bytes:
    """Remove the sole image payload after validating the full external package."""
    admission = parse(data)
    layout = resident_layout(admission, len(data))
    return data[: layout.image_offset] + data[layout.image_offset + layout.image_bytes :]


def reconstruct_package(stored: bytes, live_image: bytes, base: int) -> bytes:
    """Recover and validate canonical evidence from an actual resident snapshot.

    The caller must also compare its SHA with the independently selected
    canonical package. Mutable BSS is deliberately not an input. A real ELF
    with zero initialized writable data is separately required by the builders;
    the AXRT wire format alone cannot establish that property.
    """
    if not HEADER_BYTES + 64 <= len(stored) <= MAX_PACKAGE:
        raise ValueError("Stored finalizer package extent")
    canonical = struct.unpack_from("<I", stored, 16)[0]
    code_offset, code_bytes = struct.unpack_from("<2I", stored, 640 + 8 * 5)
    if (
        not HEADER_BYTES <= canonical <= MAX_PACKAGE
        or code_offset & 3
        or not HEADER_BYTES <= code_offset <= len(stored) - 64
    ):
        raise ValueError("Stored finalizer image header range")
    image, bss, entry, count, extent = struct.unpack_from("<5I", stored, code_offset + 20)
    hole = code_offset + 64
    if (
        image < 4
        or image & 3
        or bss & 3
        or entry
        or len(live_image) != image
        or len(stored) != canonical - image
        or extent != code_bytes
        or code_bytes != 64 + image + 4 * count
        or count > image // 4
        or 4 * count > len(stored) - hole
        or base & 7
        or not 0 < base <= 0xFFFFFFFF - image - bss
    ):
        raise ValueError("Stored finalizer executable layout")
    original = bytearray(live_image)
    previous = -1
    for index in range(count):
        (site,) = struct.unpack_from("<I", stored, hole + 4 * index)
        if site & 3 or site <= previous or site > image - 4:
            raise ValueError("Stored finalizer relocation site")
        (value,) = struct.unpack_from("<I", original, site)
        if value < base or ((value - base) & ~1) >= image + bss:
            raise ValueError("Resident finalizer relocation target")
        struct.pack_into("<I", original, site, value - base)
        previous = site
    result = stored[:hole] + bytes(original) + stored[hole:]
    admission = parse(result)
    layout = resident_layout(admission, len(result))
    if layout.stored_bytes != len(stored) or layout.image_offset != hole:
        raise ValueError("Resident finalizer canonical mapping")
    return result


def original_layout(admission: Admission) -> ImageLayout:
    """Bind the executable target to the exact original-image digest in its plan.

    This is an image identity check, not permission to execute or restore it.
    The generic wire codec also remains usable with synthetic test evidence.
    """
    layout = image_layout(admission.code["firmware_revision"])
    if admission.ready_record.hashes[Binding.ORIGINAL_IMAGE].hex() != layout.original_sha256:
        raise ValueError("Finalizer executable and original firmware targets differ")
    return layout


def parse(data: bytes) -> Admission:
    if not HEADER_BYTES <= len(data) <= MAX_PACKAGE:
        raise ValueError("Finalizer package extent")
    magic, version, header, size, scope, original, installed = struct.unpack_from("<8s6I", data)
    if (
        magic != b"AXFADM01"
        or (version, header, size, scope) != (1, HEADER_BYTES, len(data), 1)
        or not 0 < original <= installed
        or not any(data[32:64])
        or not any(data[64:96])
        or struct.unpack_from("<I", data, 96)[0] > 1
        or any(data[108:128])
        or any(data[712:HEADER_BYTES])
    ):
        raise ValueError("Finalizer package header/model scope")
    record = decode(data[128:640])
    if (
        record.phase != Phase.FINAL_PURGE_READY
        or record.generation != 7
        or record.typed
        or record.cursor
        or record.status
    ):
        raise ValueError("Finalizer requires the native generation-seven typed-zero READY template")
    segments = {}
    end = HEADER_BYTES
    for index, binding in enumerate(SEGMENTS):
        offset, count = struct.unpack_from("<2I", data, 640 + 8 * index)
        if offset != end or not count or count > len(data) - end:
            raise ValueError("Finalizer segment extent/order")
        segment = data[offset : offset + count]
        if hashlib.sha256(segment).digest() != record.hashes[binding]:
            raise ValueError(f"Finalizer actual {binding.name} evidence hash")
        segments[binding] = segment
        end += count
        padding = -end % 4
        if padding > len(data) - end or any(data[end : end + padding]):
            raise ValueError("Finalizer segment padding")
        end += padding
    mode, proof_offset, proof_bytes = struct.unpack_from("<3I", data, 96)
    proof = None
    if mode:
        if proof_offset != end or proof_bytes != 1024 or len(data) - end != 1024:
            raise ValueError("Finalizer control-proof extent")
        proof = data[end:]
        validate_control_proof(proof, record)
    elif proof_offset or proof_bytes or end != len(data):
        raise ValueError("Finalizer package trailing bytes")
    code = parse_axrt(segments[Binding.FINALIZER_IMAGE])
    if (
        code["format"] != 1
        or code["entry_offset"]
        or code["image_bytes"] + code["bss_bytes"] + ((len(data) - code["image_bytes"] + 7) & ~7)
        > MAX_RESIDENT
    ):
        raise ValueError("Finalizer executable/resident budget")
    return Admission(
        record,
        segments,
        original,
        installed,
        data[32:64].hex(),
        data[64:96].hex(),
        code,
        hashlib.sha256(data).hexdigest(),
        proof,
    )


def pack(
    record: Record,
    segments: dict[Binding, bytes],
    *,
    original_bytes: int,
    installed_bytes: int,
    installed_sha256: str,
    source_nand_sha256: str,
    control_proof: bytes | None = None,
) -> bytes:
    if set(segments) != set(SEGMENTS):
        raise ValueError("The complete independently verified evidence is required")
    data = bytearray(HEADER_BYTES)
    struct.pack_into(
        "<8s6I",
        data,
        0,
        b"AXFADM01",
        1,
        HEADER_BYTES,
        0,
        1,
        original_bytes,
        installed_bytes,
    )
    installed_hash, source_hash = bytes.fromhex(installed_sha256), bytes.fromhex(source_nand_sha256)
    if len(installed_hash) != 32 or len(source_hash) != 32:
        raise ValueError("Expected SHA256 bindings")
    data[32:64], data[64:96] = installed_hash, source_hash
    data[128:640] = encode(record)
    for index, binding in enumerate(SEGMENTS):
        value = segments[binding]
        struct.pack_into("<2I", data, 640 + 8 * index, len(data), len(value))
        data.extend(value)
        data.extend(bytes(-len(data) % 4))
    if control_proof is not None:
        validate_control_proof(control_proof, record)
        struct.pack_into("<3I", data, 96, 1, len(data), len(control_proof))
        data.extend(control_proof)
    struct.pack_into("<I", data, 16, len(data))
    result = bytes(data)
    parse(result)
    return result


def relocated_image(admission: Admission, base: int) -> bytes:
    """Reconstruct only immutable loaded bytes, with actual ordered relocations."""
    metadata = admission.code
    if not 0 < base <= 0xFFFFFFFF - metadata["image_bytes"] - metadata["bss_bytes"]:
        raise ValueError("Resident load address")
    code = admission.segments[Binding.FINALIZER_IMAGE]
    image = bytearray(code[64 : 64 + metadata["image_bytes"]])
    for index in range(metadata["reloc_count"]):
        (site,) = struct.unpack_from("<I", code, 64 + len(image) + 4 * index)
        (value,) = struct.unpack_from("<I", image, site)
        struct.pack_into("<I", image, site, value + base)
    return bytes(image)


def validate_control_proof(proof: bytes, ready: Record) -> Record:
    if len(proof) != 1024 or struct.unpack_from("<8s2I", proof) != (b"AXFCTL01", 1, 1024):
        raise ValueError("Actual native control-proof layout")
    sealed_bytes = proof[64:576]
    sealed = decode(sealed_bytes)
    if (
        proof[16:32] != ready.transaction
        or proof[32:64] != hashlib.sha256(sealed_bytes).digest()
        or sealed.phase != Phase.TERMINAL_SEALED
        or sealed.status
        or sealed.typed
        or sealed.cursor != sealed.total
        or sealed.total != ready.total
        or sealed.generation <= ready.generation
        or sealed.transaction != ready.transaction
        or sealed.capture_sequence != ready.capture_sequence
        or sealed.boot_sequence != ready.boot_sequence
        or sealed.hashes[:11] != ready.hashes[:11]
    ):
        raise ValueError("Control proof does not seal the admitted transaction")
    for index in range(2):
        c = proof[576 + 224 * index : 800 + 224 * index]
        size, slots, links = struct.unpack_from("<3I", c, 20)
        if (
            c[:18] != f"AXUR{index}.DAT".encode("utf-16le")
            or any(c[18:20])
            or size != 512
            or not 1 <= slots <= 2
            or links != 1
            or any(c[32 + slots * 48 : 128])
            or c[136:168] != proof[32:64]
            or any(c[168:])
        ):
            raise ValueError("Control proof lacks exact fresh control identities")
    return sealed
