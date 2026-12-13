"""Build an auditable, reversible migration plan from an exact file inventory."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from aspex_manager.app_transfer import original_name_key
from aspex_manager.protocol import ProtocolError
from firmware.compatibility import Profile, load_profile
from firmware.layout import LAYOUTS
from firmware.sb_gate import GateReport, inspect
from migration.snapshot import FileRecord, validate_inventory
from migration.typed import PLATFORM_APP_NAME, Transformation, is_platform_entry, migrate_file
from migration.values import EXTENDED_COMMANDS

FUNCTION_TEMPLATES = {19148: 0x45A348, 17818: 0x459D00}
TEMPLATE_SHA256 = "4557328b24474fd0de975665c052545f62912f8d7213bd78760cb9bcdbc0a195"


def stock_revision(image_sha256: str) -> int | None:
    """Identify an exact original image, without assigning unknown images a default."""
    return next(
        (
            revision
            for revision, layout in LAYOUTS.items()
            if layout.original_sha256 == image_sha256
        ),
        None,
    )


@dataclass(frozen=True)
class StockProfile:
    image_sha256: str
    function_template: bytes
    configuration_tag: bytes

    @classmethod
    def from_image(cls, image: bytes) -> StockProfile:
        digest = hashlib.sha256(image).hexdigest()
        revision = stock_revision(digest)
        if revision is None:
            raise ValueError("Migration requires an exact supported unmodified ARM image")
        profile = load_profile(revision)
        gate: GateReport = {}
        sections = inspect(image, gate)
        base = profile["hvmi_virtual_base"]
        address = FUNCTION_TEMPLATES[revision]
        template = sections["hvmi"][address - base : address - base + 400]
        # calc.settings' format tag belongs to the original initialized RAM
        # configuration, emitted by an SB LOAD, not the flat hvmi section.
        host = sections["host"]
        at = 0
        configuration_tag: bytes | None = None
        while at < len(host):
            opcode = host[at + 1]
            address, size, _ = struct.unpack_from("<III", host, at + 4)
            at += 16
            if opcode == 2:
                if address <= 0x3CA8 and address + size >= 0x3CAC:
                    offset = at + 0x3CA8 - address
                    configuration_tag = host[offset : offset + 4]
                at += (size + 15) & ~15
        if len(template) != 400 or configuration_tag is None:
            raise ValueError("The original migration profile is incomplete")
        result = cls(digest, template, configuration_tag)
        verified_stock_profile(result)
        return result


def verified_stock_profile(profile: StockProfile) -> Profile:
    """Require the pinned image, Function bytes and original serialized-format tag."""
    revision = stock_revision(profile.image_sha256)
    if (
        revision is None
        or hashlib.sha256(profile.function_template).hexdigest() != TEMPLATE_SHA256
        or profile.configuration_tag != b"\x3c\0\0\0"
    ):
        raise ValueError("The archive does not contain an exact supported original profile")
    return load_profile(revision)


@dataclass(frozen=True)
class PlannedFile:
    original: FileRecord
    replacement: bytes
    classification: str
    references: tuple[dict[str, int | str], ...] = ()
    native_app_id: int | None = None
    failure: str | None = None

    @property
    def changed(self) -> bool:
        return self.replacement != self.original.data


@dataclass(frozen=True)
class MigrationPlan:
    profile: StockProfile
    files: tuple[PlannedFile, ...]
    blockers: tuple[str, ...]
    mode: str = "uninstall"
    remove_platform: bool = False

    @property
    def transformable(self) -> bool:
        """Only a file-format gate; this does not authorize a physical update."""
        return not self.blockers

    def summary(self) -> dict[str, object]:
        return {
            "firmware_sha256": self.profile.image_sha256,
            "files": len(self.files),
            "original_bytes": sum(len(item.original.data) for item in self.files),
            "changed_files": sum(item.changed for item in self.files),
            "native_workspaces": sum(item.native_app_id is not None for item in self.files),
            "command_bindings": sum(len(item.references) for item in self.files),
            "blockers": list(self.blockers),
            "file_transformations_available": self.transformable,
            "physical_removal_validated": False,
        }


def make_plan(
    files: tuple[FileRecord, ...],
    profile: StockProfile,
    mode: str = "uninstall",
    *,
    remove_platform: bool = False,
) -> MigrationPlan:
    if mode not in ("uninstall", "legacy"):
        raise ValueError("Unknown migration mode")
    if remove_platform and mode != "uninstall":
        raise ValueError("Platform removal is unavailable during legacy upgrade preparation")
    commands = EXTENDED_COMMANDS if mode == "uninstall" else EXTENDED_COMMANDS - {"ASPEXRT"}
    validate_inventory(files)
    planned: list[PlannedFile] = []
    blockers: list[str] = []
    catalog_names: tuple[str, ...] | None = None
    if remove_platform and not any(is_platform_entry(item.name, item.data) for item in files):
        blockers.append(f"Platform removal requires an archived canonical {PLATFORM_APP_NAME}")
    app_files = {
        original_name_key(item.name[:-6]): item.name
        for item in files
        if item.name.casefold().endswith(".hpapp")
    }
    if len(app_files) != sum(item.name.casefold().endswith(".hpapp") for item in files):
        blockers.append("App filenames have conflicting original name aliases")
    for item in files:
        result: Transformation | None = None
        failure: str | None = None
        try:
            result = migrate_file(
                item.name,
                item.data,
                profile.function_template,
                profile.configuration_tag,
                commands,
                preserve_native=mode == "legacy",
                remove_platform=remove_platform,
            )
        except (ValueError, ProtocolError, IndexError, struct.error) as error:
            failure = str(error)
            blockers.append(f"{item.name}: {failure}")
        if result is None:
            planned.append(PlannedFile(item, item.data, "unclassified", failure=failure))
            continue
        if result.classification == "stock-settings":
            catalog_names = result.workspace_names
        planned.append(
            PlannedFile(
                item,
                result.data,
                result.classification,
                tuple(
                    {
                        "record": ref.record,
                        "name": ref.reference.name,
                        "object_offset": ref.reference.object_offset,
                        "name_offset": ref.reference.name_offset,
                    }
                    for ref in result.references
                ),
                result.native_app_id,
            )
        )
    if catalog_names is None:
        blockers.append("A fully classified calc.settings inventory is required")
    else:
        for name in catalog_names:
            if original_name_key(name) not in app_files:
                blockers.append(f"Catalog App {name!r} has no matching archived .hpapp file")
    return MigrationPlan(profile, tuple(planned), tuple(blockers), mode, remove_platform)
