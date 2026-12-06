"""Validate native App workspace exports before a profile-gated model restore.

This module has no device I/O. The caller must supply a complete original
Catalog name/alias inventory and independently established application IDs.
The original F7 receiver can replace an existing App, so collision checks are
mandatory even when the only intended change is the workspace's outer name.
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Collection
from dataclasses import dataclass

from aspex_manager.protocol import AppSections, ProtocolError, StockObject
from runtime.tools.axf import TLV, WORKSPACE_TAG, decode_metadata

STOCK_HEADER = struct.Struct("<7I")
CATALOG_HEADER = struct.Struct("<8I")
WORKSPACE_HEADER = struct.Struct("<III")
CATALOG_MAGIC = 0x41435841
WORKSPACE_MAGIC = 0x31465357


def app_name(name: str) -> str:
    """Accept one explicit stock typed-file component; never sanitize silently."""
    if (
        not name
        or len(name.encode("utf-16le")) > 62
        or any(ord(char) < 32 or char in '/\\:*?"<>|' for char in name)
        or name.startswith("&")
        or name.endswith((" ", "."))
    ):
        raise ValueError("Use an App name of 1–31 UTF-16 units without reserved path characters")
    return name


def original_name_key(name: str) -> str:
    """Rev 19148 0x10C976: ignore leading &, equate space and underscore.

    Case remains significant. Built-in localized names must additionally be
    supplied by the profile-specific Catalog reader; this is not enumeration.
    """
    return name.removeprefix("&").replace(" ", "_")


@dataclass(frozen=True)
class WorkspaceBlob:
    name: bytes
    data: bytes

    @classmethod
    def parse(cls, payload: bytes) -> WorkspaceBlob:
        if len(payload) < WORKSPACE_HEADER.size:
            raise ProtocolError("Truncated Catalog workspace record")
        magic, name_bytes, data_bytes = WORKSPACE_HEADER.unpack_from(payload)
        if (
            magic != WORKSPACE_MAGIC
            or not name_bytes
            or name_bytes > len(payload) - WORKSPACE_HEADER.size
            or data_bytes != len(payload) - WORKSPACE_HEADER.size - name_bytes
        ):
            raise ProtocolError("Invalid Catalog workspace record extent")
        name_end = WORKSPACE_HEADER.size + name_bytes
        name = payload[WORKSPACE_HEADER.size : name_end]
        if b"\0" in name:
            raise ProtocolError("Catalog workspace name contains a NUL byte")
        # The C ABI accepts a nonempty NUL-terminated byte name, not a path.
        # Preserve its bytes even when an application did not use UTF-8.
        return cls(name, payload[name_end:])


@dataclass(frozen=True)
class NativeWorkspace:
    item: StockObject
    sections: AppSections
    app_id: int
    app_version: int
    state: int
    entry_kind: int
    workspace_blobs: tuple[WorkspaceBlob, ...]

    @classmethod
    def parse(cls, message: bytes) -> NativeWorkspace:
        item = StockObject.parse(message)
        sections = AppSections.parse(message)
        app_name(item.name)
        if item.index != 0:
            raise ProtocolError("The supported native App export has object index zero")
        data = sections.body
        if len(data) < STOCK_HEADER.size + CATALOG_HEADER.size:
            raise ProtocolError("Truncated native App body")
        stock_type, stock_schema, _, _, _, _, body_bytes = STOCK_HEADER.unpack_from(data)
        if stock_type != 15 or stock_schema != 1 or body_bytes != len(data) - STOCK_HEADER.size:
            raise ProtocolError("Only complete class-15 schema-1 App bodies can be restored")
        magic, schema, size, app_id, version, state, entry_kind, metadata_bytes = (
            CATALOG_HEADER.unpack_from(data, STOCK_HEADER.size)
        )
        if (
            magic != CATALOG_MAGIC
            or schema != 1
            or size != body_bytes
            or metadata_bytes != body_bytes - CATALOG_HEADER.size
            or not 0 < app_id <= 0x7FFFFFFF
            or not 0 < version <= 0x7FFFFFFF
            or entry_kind > 1
        ):
            raise ProtocolError("Invalid native Catalog body identity or extent")
        metadata = data[STOCK_HEADER.size + CATALOG_HEADER.size :]
        cursor = 0
        ordinary = bytearray()
        blobs = []
        names: set[bytes] = set()
        while cursor < len(metadata):
            if len(metadata) - cursor < TLV.size:
                raise ProtocolError("Truncated native Catalog metadata header")
            kind, flags, count = TLV.unpack_from(metadata, cursor)
            start = cursor + TLV.size
            end = start + count
            padded_end = (end + 3) & ~3
            if flags or padded_end > len(metadata) or any(metadata[end:padded_end]):
                raise ProtocolError("Invalid native Catalog metadata extent, flags or padding")
            if kind == WORKSPACE_TAG:
                blob = WorkspaceBlob.parse(metadata[start:end])
                if blob.name in names:
                    raise ProtocolError("Duplicate native Catalog workspace name")
                names.add(blob.name)
                blobs.append(blob)
            else:
                ordinary.extend(metadata[cursor:padded_end])
            cursor = padded_end
        # Use the SDK's existing validator for all non-workspace metadata.
        decode_metadata(bytes(ordinary))
        return cls(item, sections, app_id, version, state, entry_kind, tuple(blobs))

    def summary(self) -> dict[str, object]:
        return {
            "name": self.item.name,
            "app_id": self.app_id,
            "app_version": self.app_version,
            "state": self.state,
            "entry_kind": self.entry_kind,
            "message_sha256": self.item.sha256,
            "sections": [
                {"kind": kind, "bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
                for kind, value in (
                    ("body", self.sections.body),
                    ("note", self.sections.note),
                    ("program", self.sections.program),
                )
            ],
            "workspace_blobs": [
                {
                    "name_hex": blob.name.hex(),
                    "bytes": len(blob.data),
                    "sha256": hashlib.sha256(blob.data).hexdigest(),
                }
                for blob in self.workspace_blobs
            ],
        }


@dataclass(frozen=True)
class AppRestorePlan:
    source: NativeWorkspace
    target: NativeWorkspace


def prepare_restore(
    message: bytes,
    *,
    name: str | None,
    existing_names: Collection[str],
    available_app_ids: Collection[int],
) -> AppRestorePlan:
    """Preserve all three sections and refuse overwrite or a missing dependency."""
    source = NativeWorkspace.parse(message)
    target_name = app_name(source.item.name if name is None else name)
    key = original_name_key(target_name)
    if any(original_name_key(existing) == key for existing in existing_names):
        raise ValueError("The destination matches an existing original App name or alias")
    if source.app_id not in available_app_ids:
        raise ValueError("Install the matching native application before restoring its workspace")
    encoded_name = target_name.encode("utf-16le")
    # Byte 9 is undefined in the stock export and ignored by its receiver.
    # Initialize it to zero; do not modify body, Note or Program bytes.
    payload = bytes((2, len(encoded_name), 0, 0)) + encoded_name + source.item.payload
    if len(payload) > 0x7FFFFFFF:
        raise ValueError("App transfer exceeds the original signed byte count")
    target = NativeWorkspace.parse(b"\xf7\x01" + struct.pack(">I", len(payload)) + payload)
    if target.sections != source.sections:
        raise AssertionError("Renaming an App changed its original sections")
    return AppRestorePlan(source, target)
