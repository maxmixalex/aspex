"""Pure bounded records for original-directory archive v2; no device access."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from migration.msc_format import SUPPORTED_REVISIONS

MAX_SLOT = 0x03FFFFFE
MAX_FILE_BYTES = 0x7FFFFFFF
SFN_ONLY, VALID_LFN, UNRESOLVED_LFN = 1, 2, 3
SFN, LFN, OUTER = 1, 2, 3
DIRECTORY_START, OUTER_BOUNDARY = 1, 2
NOT_FOUND = 0xF030500C - 0x100000000
DIRECTORY_END = 0xF030501F - 0x100000000
LFN_OFFSETS = (1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30)


def u32(data: bytes, offset: int) -> int:
    return int(struct.unpack_from("<I", data, offset)[0])


def i32(data: bytes, offset: int) -> int:
    return int(struct.unpack_from("<i", data, offset)[0])


def component(raw: bytes) -> bool:
    """Validate an original UTF16 component without normalizing surrogate units."""
    if not raw or len(raw) > 510 or len(raw) % 2:
        return False
    units = struct.unpack("<" + "H" * (len(raw) // 2), raw)
    forbidden = {ord(char) for char in '"*/:<>?\\|'}
    return (
        all(unit >= 32 and unit != 0xFFFF and unit not in forbidden for unit in units)
        and units not in ((46,), (46, 46))
        and units[-1] not in (32, 46)
    )


def short_alias(raw: bytes, *, directory: bool = False) -> bytes:
    """Derive the reviewed original SFN projection, preserving its raw input."""
    if (
        len(raw) != 32
        or raw[0] in (0, 0xE5)
        or raw[11] & 0x08
        or bool(raw[11] & 0x10) != directory
        or (
            directory
            and (
                raw[11] & 0xC0
                or u32(raw, 28)
                or (
                    int.from_bytes(raw[20:22], "little") << 16
                    | int.from_bytes(raw[26:28], "little")
                )
                not in range(2, 0x0FFFFFF0)
            )
        )
    ):
        raise ValueError("Raw SFN is not an active ordinary file")
    base = raw[:8].rstrip(b" ")
    extension = raw[8:11].rstrip(b" ")
    if not base or b" " in base or b" " in extension:
        raise ValueError("Raw SFN has unsupported internal padding")
    if base[0] == 5:
        base = b"\xe5" + base[1:]
    dotted = base + (b"." + extension if extension else b"")
    encoded = b"".join(bytes((value, 0)) for value in dotted)
    if not component(encoded):
        raise ValueError("Raw SFN cannot provide a bounded open component")
    return encoded


def lfn_checksum(raw_sfn: bytes) -> int:
    result = 0
    for value in raw_sfn[:11]:
        result = (((result & 1) << 7) + (result >> 1) + value) & 255
    return result


def derive_lfn(raw_sfn: bytes, slots: tuple[bytes, ...]) -> tuple[int, bytes, str]:
    """Classify raw slots; malformed bytes remain available to the caller."""
    if len(raw_sfn) != 32:
        raise ValueError("LFN classification requires one exact raw SFN slot")
    if not slots:
        return SFN_ONLY, b"", "sfn-only"
    if len(slots) > 20:
        raise ValueError("Raw LFN chain exceeds the capture bound")
    units: list[int] = []
    checksum = lfn_checksum(raw_sfn)
    for index, raw in enumerate(slots):
        expected_ordinal = index + 1 + (0x40 if index + 1 == len(slots) else 0)
        if (
            len(raw) != 32
            or raw[0] != expected_ordinal
            or raw[11:14] != bytes((15, 0, checksum))
            or raw[26:28] != b"\0\0"
        ):
            return UNRESOLVED_LFN, b"", "lfn-header-or-checksum"
        units.extend(struct.unpack_from("<H", raw, offset)[0] for offset in LFN_OFFSETS)
    if 0 in units:
        end = units.index(0)
        if any(value != 0xFFFF for value in units[end + 1 :]):
            return UNRESOLVED_LFN, b"", "lfn-padding-after-terminator"
        units = units[:end]
    if not 1 <= len(units) <= 255 or 0xFFFF in units:
        return UNRESOLVED_LFN, b"", "lfn-length-or-embedded-padding"
    if (len(units) + 12) // 13 != len(slots):
        return UNRESOLVED_LFN, b"", "lfn-redundant-slots"
    name = struct.pack("<" + "H" * len(units), *units)
    if not component(name):
        return UNRESOLVED_LFN, b"", "lfn-unusable-open-component"
    return VALID_LFN, name, "bounded-valid-lfn-component"


@dataclass(frozen=True)
class RawSlot:
    index: int
    role: int
    token_low: int
    token_high: int
    raw: bytes

    @property
    def token(self) -> tuple[int, int]:
        return self.token_low, self.token_high


@dataclass(frozen=True)
class Identity:
    raw: bytes
    ordinal: int
    sfn_slot: int
    entry: bytes
    slots: tuple[RawSlot, ...]
    chain_status: int
    long_name: bytes
    alias_name: bytes
    lfn_validation: str
    boundary_kind: int

    @property
    def sha256(self) -> bytes:
        return hashlib.sha256(self.raw).digest()

    @property
    def attributes(self) -> int:
        return self.entry[0]

    @property
    def size(self) -> int:
        return u32(self.entry, 4)

    def manifest(self) -> dict[str, object]:
        return {
            "raw_identity_sha256": self.sha256.hex(),
            "raw_identity_payload_hex": self.raw.hex(),
            "original_entry_hex": self.entry.hex(),
            "scope_id": 0,
            "sfn_slot": self.sfn_slot,
            "sfn_location_words": list(self.slots[0].token),
            "raw_identity_observed": True,
            "raw_read_method": "complementary-prefill-equal-rereads",
            "raw_read_count_proven": False,
            "atomic_snapshot_proven": False,
            "lfn_validation": self.lfn_validation,
            "chain_status": self.chain_status,
            "boundary_kind": self.boundary_kind,
            "observed_alias_utf16_hex": self.alias_name.hex(),
            "derived_long_name_utf16_hex": self.long_name.hex(),
            "name_resolution": "unresolved-lfn" if self.chain_status == 3 else "raw-component",
            "raw_slots": [
                {
                    "index": slot.index,
                    "role": slot.role,
                    "token_words": list(slot.token),
                    "raw_hex": slot.raw.hex(),
                }
                for slot in self.slots
            ],
        }


def decode_identity(data: bytes, *, directory: bool = False) -> Identity:
    if len(data) < 144 or len(data) > 1152 or (len(data) - 96) % 48:
        raise ValueError("Invalid raw identity extent")
    ordinal, scope, sfn_slot, count, flags, declared_chain = struct.unpack_from("<6I", data, 8)
    entry = data[32:72]
    name_units, method, boundary = struct.unpack_from("<3I", data, 72)
    if (
        data[:4] != b"AXI2"
        or u32(data, 4) != len(data)
        or ordinal >= 65536
        or scope
        or sfn_slot > MAX_SLOT
        or count != (len(data) - 96) // 48
        or flags != 3
        or method != 1
        or any(data[84:96])
        or u32(entry, 12) != sfn_slot + 1
        or u32(entry, 4) > MAX_FILE_BYTES
    ):
        raise ValueError("Raw identity fields, index arithmetic or reserved bytes differ")
    slots = tuple(
        RawSlot(
            u32(data, at),
            u32(data, at + 4),
            u32(data, at + 8),
            u32(data, at + 12),
            data[at + 16 : at + 48],
        )
        for at in range(96, len(data), 48)
    )
    for index, slot in enumerate(slots):
        if index > sfn_slot or slot.index != sfn_slot - index or slot.token_high & 0x80000000:
            raise ValueError("Raw slot index or signed location token is invalid")
    first = slots[0]
    if (
        first.role != SFN
        or first.token == (0, 0)
        or first.token != struct.unpack_from("<2I", entry, 32)
        or first.raw[11] != entry[0]
        or u32(first.raw, 28) != u32(entry, 4)
    ):
        raise ValueError("Raw SFN does not match the enumerated entry")
    if boundary == DIRECTORY_START:
        if slots[-1].index != 0 or any(slot.role != LFN for slot in slots[1:]):
            raise ValueError("Directory-start boundary is inconsistent")
        lfn = slots[1:]
    elif boundary == OUTER_BOUNDARY:
        if len(slots) < 2 or slots[-1].role != OUTER or slots[-1].raw[11] == 15:
            raise ValueError("Missing non-LFN outer boundary")
        lfn = slots[1:-1]
        if any(slot.role != LFN for slot in lfn):
            raise ValueError("Unexpected raw slot role before the boundary")
    else:
        raise ValueError("Unknown raw identity boundary kind")
    if any(slot.raw[11] != 15 for slot in lfn):
        raise ValueError("LFN slot role differs from its raw attribute")
    alias = short_alias(first.raw, directory=directory)
    dotted = bytes(alias[::2])
    if entry[16:32] != dotted.ljust(16, b"\0"):
        raise ValueError("Reported short alias differs from the raw SFN projection")
    chain, long_name, classification = derive_lfn(first.raw, tuple(slot.raw for slot in lfn))
    if declared_chain != chain or name_units != len(long_name) // 2:
        raise ValueError("Declared LFN classification differs from the raw chain")
    return Identity(
        data, ordinal, sfn_slot, entry, slots, chain, long_name, alias, classification, boundary
    )


@dataclass(frozen=True)
class Scope:
    raw: bytes
    descriptor: int

    @property
    def sha256(self) -> bytes:
        return hashlib.sha256(self.raw).digest()


def decode_scope(data: bytes, *, revision: int = 19148) -> Scope:
    if (
        revision not in SUPPORTED_REVISIONS
        or len(data) != 67
        or data[:4] != b"AXD2"
        or struct.unpack_from("<5I", data, 4) != (67, 0, 1, revision, 3)
        or i32(data, 24) < 0
        or struct.unpack_from("<3I", data, 28) != (1, 1, 1)
        or any(data[40:64])
        or data[64:] != b"*.*"
    ):
        raise ValueError("Invalid original directory scope")
    return Scope(data, i32(data, 24))


@dataclass(frozen=True)
class OpenObservation:
    raw: bytes
    long_attempted: int
    long_result: int
    alias_attempted: int
    alias_result: int
    selected_kind: int
    selected_name: bytes

    def manifest(self) -> dict[str, object]:
        return {
            "open_observation_hex": self.raw.hex(),
            "long_attempted": bool(self.long_attempted),
            "long_result": self.long_result if self.long_attempted else None,
            "alias_attempted": bool(self.alias_attempted),
            "alias_result": self.alias_result if self.alias_attempted else None,
            "selected_kind": "long" if self.selected_kind == 1 else "alias",
            "selected_open_path_utf16_hex": self.selected_name.hex(),
            "opened_handle_to_raw_slot_proven": False,
        }


def decode_open(data: bytes, identity: Identity) -> OpenObservation:
    if len(data) < 80 or len(data) > 1130:
        raise ValueError("Invalid original open observation extent")
    long_attempted, long_result, alias_attempted, alias_result = struct.unpack_from(
        "<IiIi", data, 40
    )
    selected_kind, long_bytes, alias_bytes, selected_bytes, policy, reserved = struct.unpack_from(
        "<6I", data, 56
    )
    if (
        data[:4] != b"AXO2"
        or u32(data, 4) != len(data)
        or data[8:40] != identity.sha256
        or long_attempted > 1
        or alias_attempted > 1
        or long_bytes > 510
        or not 0 < alias_bytes <= 30
        or not 0 < selected_bytes <= 510
        or (long_bytes | alias_bytes | selected_bytes) & 1
        or len(data) != 80 + long_bytes + alias_bytes + selected_bytes
        or policy != 1
        or reserved
    ):
        raise ValueError("Original open observation fields or identity binding differ")
    long_name = data[80 : 80 + long_bytes]
    alias_name = data[80 + long_bytes : 80 + long_bytes + alias_bytes]
    selected = data[80 + long_bytes + alias_bytes :]
    if long_name != identity.long_name or alias_name != identity.alias_name:
        raise ValueError("Observed open arguments differ from bounded raw components")
    if identity.chain_status == VALID_LFN:
        if not long_attempted:
            raise ValueError("Valid long component lacks its actual first open attempt")
        if long_result >= 0:
            expected = (0, 0, 1, long_name)
        elif long_result == NOT_FOUND:
            if alias_result < 0:
                raise ValueError("Alias fallback did not open a file")
            expected = (1, alias_result, 2, alias_name)
        else:
            raise ValueError("Only actual not-found permits alias fallback")
    else:
        if long_attempted or long_result or alias_result < 0:
            raise ValueError("Unresolved identity cannot invent a successful long open")
        expected = (1, alias_result, 2, alias_name)
    if (alias_attempted, alias_result, selected_kind, selected) != expected:
        raise ValueError("Selected path does not match the successful actual open attempt")
    return OpenObservation(
        data, long_attempted, long_result, alias_attempted, alias_result, selected_kind, selected
    )


def decode_seal(
    data: bytes, identity: Identity, content_bytes: int, content_crc: int, *, excluded: bool
) -> None:
    if (
        len(data) != 64
        or data[:32] != identity.sha256
        or struct.unpack_from("<8I", data, 32)
        != (
            content_bytes,
            content_crc,
            0,
            0,
            0,
            len(identity.slots),
            1,
            12 if excluded else 7,
        )
    ):
        raise ValueError("Content EOF/close, raw post-check or identity seal differs")
    if (excluded and (content_bytes or content_crc)) or (
        not excluded and content_bytes != identity.size
    ):
        raise ValueError("Seal content extent differs from its original file")


def decode_end(data: bytes, scope: Scope, count: int, last_slot: int) -> None:
    if (
        len(data) != 80
        or data[:4] != b"AXE2"
        or struct.unpack_from("<4I", data, 4) != (80, 0, count, last_slot)
        or i32(data, 20) != DIRECTORY_END
        or i32(data, 24)
        or u32(data, 28) != 1
        or data[32:64] != scope.sha256
        or u32(data, 64) != 1
        or any(data[68:80])
    ):
        raise ValueError("Directory completion, scope binding or close observation differs")
