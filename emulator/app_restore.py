"""Read the identity-checked Rev 19148 App-name aliases without guest calls."""

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

from aspex_manager.app_transfer import NativeWorkspace, prepare_restore
from catalog.tools.observe_catalog import CatalogObserver
from emulator.contracts import CatalogSnapshot, MemoryReader, ObserverRSP
from emulator.usb_transport import HidHost

LANGUAGES = 0x4572F8
FINGERPRINTS = (
    (0x10C976, 74, "d80d8ef0431f89b12294e31ac9c4946e9b37997f1d222041f91c60cf16b4e788"),
    (0x10C9C0, 72, "ddab3af676cfa80ced400d5c85f60e11f2ea446eb575e07baf5bdb6a7571d21f"),
    (0x1095F2, 100, "ed9a4e5dbc5d64bea8e085ba6984580f06a8b1d3c31f220b75a4ff590f711ddd"),
)


@dataclass(frozen=True)
class FirmwareResources:
    """Immutable resources from the already identity-checked boot image.

    The OS pages these resources on demand. A debugger read must not cause
    page faults or guest calls just to enumerate collision aliases.
    """

    hvmi: bytes

    def read(self, address: int, size: int) -> bytes:
        offset = address - 0xE8000
        if offset < 0 or size < 0 or offset + size > len(self.hvmi):
            raise ValueError("App name resource is outside the verified hvmi section")
        return self.hvmi[offset : offset + size]


def read_catalog_aliases(reader: MemoryReader, catalog: CatalogSnapshot) -> set[str]:
    """Include every localized built-in alias used by the original lookup.

    A literal Catalog-name comparison is insufficient: the original matcher
    accepts seven language variants for a built-in App. F7 otherwise replaces
    that App before importing the supplied body. All reads stay inside the
    original firmware's immutable resource region.
    """
    for address, size, expected in FINGERPRINTS:
        if hashlib.sha256(reader.read(address, size)).hexdigest() != expected:
            raise ValueError("Original App name lookup differs from the Rev 19148 profile")
    if struct.unpack("<I", reader.read(0x109718, 4))[0] != LANGUAGES:
        raise ValueError("Original App language-table literal differs")

    def original_read(address: int, size: int) -> bytes:
        if address < 0xE8000 or size < 0 or address + size > 0x6B85B0:
            raise ValueError("App name resource is outside the original firmware region")
        value = reader.read(address, size)
        if len(value) != size:
            raise ValueError("Incomplete App name resource read")
        return value

    def word(address: int) -> int:
        return int.from_bytes(original_read(address, 4), "little")

    def name_at(address: int) -> str:
        # This is a bounded resource sanity check, not a user-name quota.
        # The original App itself has the separate 31 UTF-16-unit contract.
        data = original_read(address, 256)
        for offset in range(0, len(data), 2):
            if data[offset : offset + 2] == b"\0\0":
                return data[:offset].decode("utf-16le")
        raise ValueError("Original App name resource has no bounded terminator")

    tables = struct.unpack("<7I", original_read(LANGUAGES, 28))
    names: set[str] = set()
    for app in catalog["apps"]:
        name = app["name"]
        names.add(name)
        if not name.startswith("&"):
            continue
        resource = word(app["class_descriptor"] + 4)
        if not resource:
            continue
        for table in tables:
            if table:
                pointer = word(table + 4 * (resource & 0xFFFFFF))
                if pointer:
                    value = name_at(pointer)
                    if value:
                        names.add(value)
    return names


def restore_workspace(
    host: HidHost,
    reader: ObserverRSP,
    source: NativeWorkspace,
    name: str | None,
    out: Path,
    evidence: dict[str, object],
    resources: FirmwareResources,
) -> None:
    """Create one absent workspace through F7 and independently verify its F8.

    The runner must have verified its exact installed Bootstrap before this
    call. Existing native workspaces are read before and after the transfer;
    they are never deleted or overwritten to make a test pass.
    """
    catalog_before = CatalogObserver.read_catalog(reader)
    aliases = read_catalog_aliases(resources, catalog_before)
    evidence.update(stage="catalog_read", catalog_before=catalog_before, source=source.summary())
    evidence["existing_name_aliases"] = sorted(aliases)
    evidence["name_alias_resources"] = "verified boot-image hvmi; no guest page-in"
    native_before: dict[str, NativeWorkspace] = {}
    for app in catalog_before["apps"]:
        if app["type"] == 15:
            message = host.get_app(app["name"])
            native_before[app["name"]] = NativeWorkspace.parse(message)
    plan = prepare_restore(
        source.item.message,
        name=name,
        existing_names=aliases,
        available_app_ids={app.app_id for app in native_before.values()},
    )
    evidence.update(stage="preflight_passed", target=plan.target.summary())
    target_name = plan.target.item.name
    (out / "app-restore.input.f7").write_bytes(source.item.message)
    (out / "app-restore.request.f7").write_bytes(plan.target.item.message)
    evidence["f7_response_reports"] = [
        packet.hex() for packet in host.send_message(plan.target.item.message)
    ]
    evidence["stage"] = "f7_completed"
    catalog_after = CatalogObserver.read_catalog(reader)
    evidence["catalog_after"] = catalog_after
    created = [app for app in catalog_after["apps"] if app["name"] == target_name]
    if len(created) != 1 or created[0]["type"] != 15 or created[0]["schema"] != 1:
        raise RuntimeError("F7 did not register the requested native workspace; F8 was not sent")
    # Missing type-2 lookups are unsafe in the original sender. Registration
    # must be observed before requesting the new name through F8.
    received = NativeWorkspace.parse(host.get_app(target_name))
    (out / "app-restore.readback.f7").write_bytes(received.item.message)
    evidence["readback"] = received.summary()
    evidence["content_readback_equal"] = plan.target.item.equivalent(received.item)
    evidence["sections_readback_equal"] = plan.target.sections == received.sections
    if not evidence["content_readback_equal"] or not evidence["sections_readback_equal"]:
        raise RuntimeError("Restored native workspace differs from the original three sections")
    preservation: list[dict[str, object]] = []
    evidence["existing_native_workspaces"] = preservation
    present_names = {app["name"] for app in catalog_after["apps"]}
    for previous_name, previous in native_before.items():
        if previous_name not in present_names:
            raise RuntimeError("An existing native workspace disappeared during F7 import")
        current = NativeWorkspace.parse(host.get_app(previous_name))
        same = previous.item.equivalent(current.item)
        preservation.append({"name": previous_name, "unchanged": same})
        if not same:
            raise RuntimeError("An existing native workspace changed during F7 import")
    evidence.update(stage="readback_verified", restored=True, cold_persistence_verified=False)
