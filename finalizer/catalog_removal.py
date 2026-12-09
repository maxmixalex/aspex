"""Fail-closed evidence gates for one ordinary model Catalog deletion.

This module performs no guest operation. A passive observer feeds actual reads
and natural entry/return records before allowing its next ordinary CPU resume.
Only the exact canonical platform App can pass; companion-file resolution is
required to report absent. Any different resolved raw slot stops the model
before the first unlink mutation. This is not the journal transaction adapter.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from finalizer.file_identity import position
from finalizer.raw_directory import require
from migration.typed import is_platform_entry, migrate_settings
from tools.json_data import load_object

PLATFORM = "Aspex.hpapp".encode("utf-16le")
APP_NAME = "Aspex".encode("utf-16le")
COMPANIONS = {7: "Aspex.hpappnote".encode("utf-16le"), 8: "Aspex.hpappprgm".encode("utf-16le")}
PATHS = {2: PLATFORM, **COMPANIONS}
NOT_FOUND = 0xF030500C
SELECTED_DELETE_RETURN = 0x140C99


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Selection:
    payload: bytes
    raw_slot: bytes
    token: tuple[int, int]
    slot_index: int
    names: tuple[str, ...]
    capture_sha256: str

    def __post_init__(self) -> None:
        require(is_platform_entry("Aspex.hpapp", self.payload), "Noncanonical platform payload")
        require(len(self.raw_slot) == 32, "Incomplete archived raw slot")
        require(
            self.raw_slot[11] == 0x20 and self.raw_slot[0] not in (0, 0xE5), "Invalid platform slot"
        )
        require(
            int.from_bytes(self.raw_slot[28:32], "little") == len(self.payload),
            "Slot length differs",
        )
        require(
            self.token != (0, 0) and not self.token[1] & 0x80000000, "Invalid archived raw token"
        )
        require(0 <= self.slot_index < 1048576, "Archived slot index bound")
        require(
            len(self.names) > 1 and self.names.count("Aspex") == 1,
            "Unique retained Catalog required",
        )
        require(len(set(self.names)) == len(self.names), "Duplicate archived Catalog names")

    @property
    def cluster(self) -> int:
        return int.from_bytes(self.raw_slot[20:22], "little") << 16 | int.from_bytes(
            self.raw_slot[26:28], "little"
        )


def select_capture(capture: Path, independent: Path, plan: Path) -> Selection:
    """Check the complete preserved input before any model can be started."""
    manifest, audit, removal = load_object(capture), load_object(independent), load_object(plan)
    raw_manifest = capture.read_bytes()
    require(
        audit.get("schema") == "aspex.finalizer.independent-content-verification.v1"
        and audit.get("verified") is True
        and audit.get("capture_manifest_sha256") == digest(raw_manifest),
        "Capture lacks its exact independent verification",
    )
    require(manifest.get("content_two_pass_proven") is True, "Two full content passes required")
    rows: Any = manifest["files"]
    require(isinstance(rows, list) and len(rows) > 1, "Complete file manifest required")
    selected = settings = None
    seen_names: set[str] = set()
    for ordinal, row in enumerate(rows, 1):
        identity = row["identity"]
        require(
            identity["ordinal"] == ordinal and row["path"] == f"{ordinal:06d}.dat",
            "Capture order/path differs",
        )
        data = (capture.parent / row["path"]).read_bytes()
        require(
            len(data) == row["bytes"]
            and digest(data) == row["sha256"]
            and row["original_close"] == 0,
            "Archived content or close differs",
        )
        name_hex = identity["name"]["name_utf16_hex"]
        require(name_hex not in seen_names, "Ambiguous exact captured name")
        seen_names.add(name_hex)
        if name_hex in {name.hex() for name in COMPANIONS.values()}:
            raise ValueError("Native Catalog would also delete an archived companion")
        if name_hex == PLATFORM.hex():
            require(
                identity["name"]["kind"] == "valid-lfn", "Canonical platform name not validated"
            )
            selected = (row, data)
        elif name_hex == "calc.settings".encode("utf-16le").hex():
            settings = data
    require(selected is not None and settings is not None, "Platform or saved Catalog absent")
    assert selected is not None and settings is not None
    item, payload = selected
    names = migrate_settings(settings, settings[:4]).workspace_names
    actions: Any = removal.get("explicit_typed_removals")
    transformations: Any = removal.get("typed_transformations")
    require(
        isinstance(actions, list)
        and len(actions) == 1
        and actions[0]["name_utf16_hex"] == PLATFORM.hex()
        and actions[0]["before_sha256"] == digest(payload)
        and actions[0]["classification"] == "platform-entry-removal",
        "Native Catalog operation is not the exact selected removal",
    )
    expected = migrate_settings(settings, settings[:4], remove_platform=True)
    require(
        isinstance(transformations, list)
        and len(transformations) == 1
        and transformations[0]["name"] == "calc.settings"
        and transformations[0]["before_sha256"] == digest(settings)
        and transformations[0]["after_sha256"] == digest(expected.data)
        and not expected.references,
        "Native-only path cannot replace an additional typed transformation",
    )
    identity = item["identity"]
    return Selection(
        payload,
        bytes.fromhex(identity["raw_slot_hex"]),
        tuple(identity["token"]),
        identity["slot_index"],
        names,
        digest(raw_manifest),
    )


class CatalogRemovalEvidence:
    """No recovery or reset method: uncertain owners remain visible on failure."""

    def __init__(self, selection: Selection) -> None:
        self.selection = selection
        self.file_owner: int | None = None
        self.content = bytearray()
        self.fresh_closed = 0
        self.metadata_closed = self.partial_closed = 0
        self.catalog_started = self.catalog_completed = False
        self.typed_kind: int | None = None
        self.unlink_active = self.unlink_closed = self.slot_seen = False
        self.typed_results: list[tuple[int, int]] = []
        self.before_addresses: tuple[int, ...] = ()
        self.target_address: int | None = None

    def opened(self, descriptor: int, record: bytes) -> None:
        require(not self.catalog_started and self.file_owner is None, "Fresh read owner conflict")
        self.file_owner = descriptor  # Retain a positive owner before identity checks.
        require(
            0 < descriptor < 4096 and len(record) == 44 and record[2] == 1,
            "Witness is not an original read-only handle",
        )
        require(position(record, 28) == self.selection.token, "Fresh handle raw-slot token differs")
        require(
            struct.unpack_from("<I", record, 4)[0]
            == struct.unpack_from("<I", record, 12)[0]
            == self.selection.cluster,
            "Fresh handle first cluster differs",
        )
        require(
            struct.unpack_from("<I", record, 8)[0] == struct.unpack_from("<I", record, 20)[0] == 0,
            "Fresh handle initial position differs",
        )
        require(
            struct.unpack_from("<I", record, 40)[0] == len(self.selection.payload),
            "Fresh handle length differs",
        )
        self.content.clear()

    def read(self, descriptor: int, offset: int, data: bytes) -> None:
        require(
            descriptor == self.file_owner and offset == len(self.content),
            "Fresh read order/owner differs",
        )
        end = offset + len(data)
        require(
            end <= len(self.selection.payload) and data == self.selection.payload[offset:end],
            "Fresh file content differs from backup",
        )
        self.content.extend(data)

    def closed(self, descriptor: int, status: int, record: bytes) -> None:
        require(
            descriptor == self.file_owner and status == 0 and len(record) == 44 and record[0] == 0,
            "Fresh close failed; owner retained",
        )
        self.file_owner = None
        if bytes(self.content) == self.selection.payload:
            self.fresh_closed += 1
        elif not self.content:
            # Original startup queries typed-file length before opening its
            # data. This successful close owns no live handle, but supplies
            # no content witness and cannot admit the Catalog mutation.
            self.metadata_closed += 1
        else:
            self.partial_closed += 1

    def catalog_begin(
        self,
        caller: int,
        addresses: tuple[int, ...],
        names: tuple[str, ...],
        target: int,
        app: bytes,
        body: bytes,
    ) -> None:
        require(
            not self.catalog_started
            and not self.catalog_completed
            and self.file_owner is None
            and self.fresh_closed > 0,
            "No fresh closed-file witness",
        )
        require(caller == SELECTED_DELETE_RETURN, "Not the ordinary selected-App delete callback")
        require(
            names == self.selection.names
            and len(addresses) == len(names)
            and len(set(addresses)) == len(addresses),
            "Live Catalog differs from saved selection",
        )
        require(
            target == addresses[names.index("Aspex")] and len(app) == 108,
            "Wrong original App object",
        )
        require(app[: len(APP_NAME) + 2] == APP_NAME + b"\0\0", "Live App name differs")
        require(
            app[72:96] + struct.pack("<I", len(body)) + body == self.selection.payload,
            "Live canonical App data differs",
        )
        self.before_addresses, self.target_address = addresses, target
        self.catalog_started = True

    def typed_begin(self, kind: int, name: bytes) -> None:
        require(
            self.catalog_started and not self.catalog_completed and self.typed_kind is None,
            "Typed removal lacks one live Catalog owner",
        )
        require(
            len(self.typed_results) < 3
            and kind == (2, 7, 8)[len(self.typed_results)]
            and name == APP_NAME,
            "Unexpected typed removal or target name",
        )
        self.typed_kind = kind
        self.unlink_active = self.unlink_closed = self.slot_seen = False

    def unlink_begin(self, name: bytes) -> None:
        require(
            self.typed_kind is not None and not self.unlink_active and not self.unlink_closed,
            "Unlink lacks a unique typed owner",
        )
        assert self.typed_kind is not None
        require(name == PATHS[self.typed_kind], "Actual original unlink path differs")
        self.unlink_active = True

    def unlink_slot(self, index: int, token: tuple[int, int], raw: bytes) -> None:
        require(
            self.unlink_active and not self.slot_seen and self.typed_kind == 2,
            "Unselected companion resolved to a real raw file",
        )
        require(
            index == self.selection.slot_index
            and token == self.selection.token
            and raw == self.selection.raw_slot,
            "Fresh unlink slot/SFN/cluster/metadata differs from backup",
        )
        self.slot_seen = True

    def unlink_end(self, status: int) -> None:
        require(self.unlink_active and self.typed_kind is not None, "Unlink return lacks owner")
        expected = 0 if self.typed_kind == 2 else NOT_FOUND
        require(
            status == expected and self.slot_seen == (self.typed_kind == 2),
            "Unlink did not prove selected deletion or companion absence",
        )
        self.unlink_active, self.unlink_closed = False, True

    def typed_end(self, status: int) -> None:
        require(
            self.typed_kind is not None and self.unlink_closed and not self.unlink_active,
            "Typed return preceded unlink completion",
        )
        expected = 0 if self.typed_kind == 2 else NOT_FOUND
        require(status == expected, "Typed return differs from original unlink")
        assert self.typed_kind is not None
        self.typed_results.append((self.typed_kind, status))
        self.typed_kind = None

    def catalog_end(self, addresses: tuple[int, ...], names: tuple[str, ...], current: int) -> None:
        require(
            self.catalog_started
            and not self.catalog_completed
            and self.typed_kind is None
            and self.typed_results == [(2, 0), (7, NOT_FOUND), (8, NOT_FOUND)],
            "Incomplete typed removal sequence",
        )
        require(
            addresses == tuple(a for a in self.before_addresses if a != self.target_address)
            and names == tuple(n for n in self.selection.names if n != "Aspex")
            and current in addresses,
            "Original manager retained/reordered an unexpected App",
        )
        self.catalog_completed = True

    def platform_ensure(self) -> None:
        require(not self.catalog_started, "Platform entry regeneration after removal began")

    def summary(self) -> dict[str, Any]:
        return {
            "fresh_original_reads_closed": self.fresh_closed,
            "original_metadata_queries_closed_without_witness": self.metadata_closed,
            "original_partial_reads_closed_without_witness": self.partial_closed,
            "file_owner": self.file_owner,
            "catalog_started": self.catalog_started,
            "catalog_completed": self.catalog_completed,
            "typed_kind": self.typed_kind,
            "unlink_active": self.unlink_active,
            "typed_results": self.typed_results,
            "normal_save_verified": False,
            "full_uninstall_acceptance": False,
            "physical_device_test": False,
        }
